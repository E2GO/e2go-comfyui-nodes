"""Small per-node text cache; never retains model or image tensors."""
from collections import OrderedDict
import hashlib
import logging
import threading
import weakref


class Identity:
    """Weak identity equality, without invoking Tensor.__eq__ or retaining it."""
    def __init__(self, value):
        self.ref = weakref.ref(value)
        self.identity = id(value)

    def __hash__(self):
        return self.identity

    def __eq__(self, other):
        return (isinstance(other, Identity) and self.ref() is not None
                and self.ref() is other.ref())


def populated(value):
    if isinstance(value, dict):
        return any(populated(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return any(populated(v) for v in value)
    return value is not None and value is not False


def encoder_stamp(clip, checkpoint):
    """Conservative identity/version stamp for a plain, unpatched encoder.

    Custom hooks and patched encoders run normally without this cache. Device
    moves are not semantic changes, but replacing tensors or modifying them
    through PyTorch invalidates the entry. No sampled-weight hash is used.
    """
    patcher = clip.patcher
    model = clip.cond_stage_model
    tokenizer = clip.tokenizer
    import torch
    object_state = []
    for name, value in sorted(getattr(patcher, 'object_patches', {}).items()):
        if value is not None and type(value) not in (str, int, float, bool, torch.dtype, torch.device):
            logging.info('[PowderQwenEnhancer] Cache bypass: custom object patch %s (%s)', name, type(value).__name__)
            return None
        object_state.append((name, type(value).__name__, str(value)))
    unsafe = [name for name in (
        'patches', 'model_options', 'forced_hooks',
        'attachments', 'callbacks', 'wrappers', 'hook_patches', 'current_hooks',
        'injections', 'additional_models',
    ) if populated(getattr(patcher, name, None))]
    if unsafe or populated(getattr(clip, 'tokenizer_options', None)):
        logging.info('[PowderQwenEnhancer] Cache bypass: encoder custom state %s', unsafe or ['tokenizer_options'])
        return None
    # Unknown subclasses may have state not represented by the core contract.
    if type(clip).__module__ != 'comfy.sd' or type(clip).__name__ != 'CLIP':
        return None
    if type(patcher).__module__ != 'comfy.model_patcher' or type(patcher).__name__ not in ('ModelPatcher', 'ModelPatcherDynamic'):
        return None
    for module in model.modules():
        if module._forward_hooks or module._forward_pre_hooks or 'forward' in module.__dict__:
            return None
    state = []
    for name, tensor in list(model.named_parameters()) + list(model.named_buffers()):
        # Dynamic VRAM replaces small layernorm Parameters on every load. Hash
        # their complete contents instead of mistaking transfers for new weights.
        # This also catches raw in-place writes to these small tensors.
        if type(tensor) in (torch.Tensor, torch.nn.Parameter) and tensor.numel() <= 16384:
            raw = tensor.detach().cpu().contiguous().reshape(-1).view(torch.uint8).numpy().tobytes()
            state.append((name, hashlib.sha256(raw).digest(), None, tuple(tensor.shape), str(tensor.dtype)))
            continue
        # Core loads weights in inference_mode: those tensors have no version
        # counter. Their supported mutation contract is patches_uuid + object
        # identity. Arbitrary raw .data writes outside that contract require
        # cache_mode=disabled (as do untracked tokenizer mutations).
        try:
            version = tensor._version
        except RuntimeError:
            if not tensor.is_inference():
                return None
            version = None
        state.append((name, Identity(tensor), version, tuple(tensor.shape), str(tensor.dtype)))
    if not state:
        return None
    stat = checkpoint.stat()
    return (Identity(clip), Identity(patcher), Identity(model), Identity(tokenizer),
            str(patcher.patches_uuid), getattr(clip, 'layer_idx', None), tuple(object_state),
            str(checkpoint), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, tuple(state))


def cache_key(clip, prompt, instructions, max_length, image, seed, temperature, task):
    # Unsupported/uninspectable inputs must execute normally, never guess a key.
    from .powder_qwen_enhancer import encoder_checkpoint, prepare_image
    try:
        stamp = encoder_stamp(clip, encoder_checkpoint(clip))
        if stamp is None:
            return None
        image_key = None
        if image is not None:
            prepared = prepare_image(image).detach().cpu().contiguous()
            image_key = (tuple(prepared.shape), hashlib.sha256(prepared.numpy().tobytes()).digest())
        key = (stamp, prompt, instructions, max_length, image_key, seed, temperature, task)
        hash(key)
        return key
    except (AttributeError, TypeError, ValueError, RuntimeError, OSError) as exc:
        logging.info('[PowderQwenEnhancer] Cache bypass: %s', exc)
        return None


def check_interrupted():
    import comfy.model_management as mm
    mm.throw_exception_if_processing_interrupted()


class TextResultCache:
    MAX_ENTRIES = 4
    MAX_BYTES = 256 * 1024

    def __init__(self):
        self.entries = OrderedDict()
        self.lock = threading.RLock()
        self.bytes = 0

    def run(self, key_fn, generate_fn, enabled=True):
        with self.lock:
            check_interrupted()
            if not enabled:
                self.entries.clear()
                self.bytes = 0
                text = generate_fn()
                check_interrupted()
                return text
            key = key_fn()
            if key is not None and key in self.entries:
                text, size = self.entries.pop(key)
                self.entries[key] = (text, size)
                check_interrupted()
                logging.info('[PowderQwenEnhancer] Reusing cached prompt; text generation skipped.')
                return text
            text = generate_fn()
            check_interrupted()
            # Never retain failures, empty results or results whose inputs
            # changed during generation. A retry remains possible.
            after_key = key_fn() if key is not None else None
            if key is not None and after_key != key:
                logging.info('[PowderQwenEnhancer] Cache not stored: encoder/input state changed during generation.')
            if key is not None and isinstance(text, str) and text and after_key == key:
                size = len(text.encode('utf8', errors='surrogatepass'))
                if size <= self.MAX_BYTES:
                    self.entries[key] = (text, size)
                    self.bytes += size
                    while len(self.entries) > self.MAX_ENTRIES or self.bytes > self.MAX_BYTES:
                        _, (_, old_size) = self.entries.popitem(last=False)
                        self.bytes -= old_size
            return text
