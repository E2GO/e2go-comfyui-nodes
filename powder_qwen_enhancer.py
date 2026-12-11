"""Generate prompt text with the Qwen-Image CLIP already in the graph.

The stock Qwen-Image loader discards the untied language head. Read only that
tensor from the SAME registered checkpoint; never load a second transformer or
patch Comfy's shared encoder/tokenizer. Imports stay lazy for CPU-only tooling.
"""
from pathlib import Path


DEFAULT_SYSTEM = ('Rewrite the user prompt as a clear English image-generation prompt. '
                  'Preserve the requested subjects, composition, style and literal text. '
                  'Return only the rewritten prompt, without commentary.')
STOP_TOKENS = (151645, 151643)
HEAD_KEYS = ('lm_head.weight', 'model.lm_head.weight')
EDIT_RULES = ('TASK: IMAGE EDITING. Rewrite only the changes requested by the user. '
              'Use the source image as context; preserve all unmentioned content, identity, '
              'geometry and lighting. Do not turn the instruction into an invented new scene. '
              'The chosen detail level may clarify requested changes, never add new ones. '
              'Keep image reference numbers and quoted lettering unchanged. '
              'Return only the final English editing instruction.')


def encoder_checkpoint(clip):
    """Use Comfy's loader provenance, not a second filename widget or a guess."""
    import folder_paths
    provenance = getattr(clip.patcher, 'cached_patcher_init', None)
    if not provenance or len(provenance) != 2:
        raise ValueError('Powder Qwen Enhancer needs CLIP from a standard CLIPLoader.')
    args = provenance[1]
    paths = args[0] if args else None
    if not isinstance(paths, (list, tuple)) or len(paths) != 1:
        raise ValueError('Powder Qwen Enhancer needs one Qwen 2.5-VL encoder checkpoint.')
    path = Path(paths[0]).resolve()
    registered = any(
        resolved and Path(resolved).resolve() == path
        for name in folder_paths.get_filename_list('text_encoders')
        for resolved in [folder_paths.get_full_path('text_encoders', name)]
    )
    if not registered or path.suffix.lower() != '.safetensors':
        raise ValueError('The shared encoder must be a registered safetensors text encoder.')
    return path


def read_head(path, shape):
    from safetensors import safe_open
    import torch
    with safe_open(str(path), framework='pt', device='cpu') as file:
        key = next((k for k in HEAD_KEYS if k in file.keys()), None)
        if key is None:
            raise ValueError('This encoder file has no lm_head weights for text generation. '
                             'Use Original prompt mode or a complete Qwen 2.5-VL checkpoint.')
        if tuple(file.get_slice(key).get_shape()) != tuple(shape):
            raise ValueError('The language head does not match the shared Qwen encoder.')
        head = file.get_tensor(key)
    if head.dtype not in (torch.bfloat16, torch.float16, torch.float32):
        raise ValueError('Quantized language heads are not supported; the head must be BF16, FP16 or FP32.')
    return head


def chat_prompt(prompt, system_prompt, has_image):
    # QwenImageTokenizer does not implement TextGenerate's system_prompt option.
    # A complete ChatML string bypasses its image-conditioning template.
    # Escape reserved delimiters in text so literal user content cannot terminate
    # a role or insert an unmatched image placeholder.
    def literal(text):
        return text.replace('<|', '< |').replace('|>', '| >')
    vision = '<|vision_start|><|image_pad|><|vision_end|>' if has_image else ''
    return (f'<|im_start|>system\n{literal(system_prompt)}<|im_end|>\n'
            f'<|im_start|>user\n{vision}{literal(prompt)}<|im_end|>\n'
            '<|im_start|>assistant\n')


def prepare_image(image):
    import math
    import torch.nn.functional as F
    if image is None:
        return None
    if image.ndim != 4 or image.shape[0] != 1 or image.shape[-1] not in (3, 4):
        raise ValueError('Powder Qwen Enhancer accepts one RGB/RGBA source image per prompt.')
    h, w = image.shape[1:3]
    if min(h, w) < 1:
        raise ValueError('The enhancer source image is empty.')
    scale = min(1.0, math.sqrt(512 * 512 / (h * w)))
    # Qwen vision requires dimensions divisible by 28. Preserve aspect ratio,
    # bound vision attention memory, and avoid zero-sized extreme panoramas.
    size = (max(28, int(h * scale / 28) * 28), max(28, int(w * scale / 28) * 28))
    if max(size) > 4096:
        raise ValueError('Resize this extreme-aspect-ratio image before prompt enhancement.')
    return F.interpolate(image[..., :3].movedim(-1, 1).float(), size=size,
                         mode='bilinear', align_corners=False).movedim(1, -1)


def image_positions(length, embeds_info, device):
    """Qwen2.5-VL single-frame MRoPE, including compact text positions after it."""
    import torch
    if not embeds_info:
        return None
    if len(embeds_info) != 1 or embeds_info[0].get('type') != 'image':
        raise ValueError('Expected exactly one Qwen vision embedding.')
    info = embeds_info[0]
    grid = info['extra'].reshape(-1, 3)
    t, h, w = map(int, grid[0].tolist())
    h, w = h // 2, w // 2
    start, count = info['index'], info['size']
    if t != 1 or count != h * w or start + count > length:
        raise ValueError('Unsupported Qwen image embedding grid.')
    pos = torch.arange(length, device=device).repeat(3, 1)
    pos[0, start:start + count] = start
    pos[1, start:start + count] = torch.arange(h, device=device).repeat_interleave(w) + start
    pos[2, start:start + count] = torch.arange(w, device=device).repeat(h) + start
    after = length - start - count
    pos[:, start + count:] = torch.arange(after, device=device) + start + max(h, w)
    return pos


def generate(clip, prompt, system_prompt, max_length, image=None, seed=0, temperature=0.7):
    import torch
    import comfy.model_management as mm
    import comfy.ops
    from comfy.text_encoders.llama import BaseGenerate, Qwen25_7BVLI

    encoder = getattr(clip.cond_stage_model, 'qwen25_7b', None)
    transformer = getattr(encoder, 'transformer', None)
    if not isinstance(transformer, Qwen25_7BVLI):
        raise ValueError('Powder Qwen Enhancer supports the Qwen 2.5-VL CLIP used by '
                         'Qwen-Image 2512 / Edit 2511. Connect their shared CLIPLoader.')
    if not 1 <= max_length <= 2048:
        raise ValueError('Enhancer max_length must be between 1 and 2048.')
    if not isinstance(seed, int) or not 0 <= seed <= 0xffffffffffffffff:
        raise ValueError('Enhancer seed must be an unsigned 64-bit integer.')
    if not 0 <= temperature <= 2:
        raise ValueError('Enhancer temperature must be between 0 and 2.')
    if len(prompt) + len(system_prompt) > 24000:
        raise ValueError('The enhancer prompt and instructions are too long (24000 characters maximum).')

    path = encoder_checkpoint(clip)
    image = prepare_image(image)
    text = chat_prompt(prompt, system_prompt, image is not None)
    tokens = clip.tokenize(text, images=[] if image is None else [image], min_length=1)
    batches = tokens.get('qwen25_7b', [])
    if len(batches) != 1 or len(batches[0]) > 4096:
        raise ValueError('The enhancer supports at most 4096 input text tokens.')
    config = transformer.model.config

    class Decoder(BaseGenerate):
        def __init__(self, model, head):
            self.model = model  # identity-shared: no clone and no module mutation
            self.head = head

        def logits(self, hidden):
            mm.throw_exception_if_processing_interrupted()
            return torch.nn.functional.linear(hidden[:, -1:].to(self.head.dtype), self.head)

    with torch.inference_mode():
        head = read_head(path, (config.vocab_size, config.hidden_size))
        device = clip.patcher.load_device
        dtype = torch.bfloat16 if mm.should_use_bf16(device) else torch.float32
        # Reserve the transient head, KV cache and working space before loading
        # CLIP. Comfy can offload a cached diffusion model to make room for them.
        kv_bytes = (len(batches[0]) + 400 + max_length) * config.num_hidden_layers * config.num_key_value_heads * config.head_dim * 2 * torch.tensor([], dtype=dtype).element_size()
        reserve = head.numel() * torch.tensor([], dtype=dtype).element_size() + kv_bytes + 1024 ** 3
        mm.load_models_gpu([clip.patcher], memory_required=reserve)
        with mm.cuda_device_context(device), comfy.ops.use_quantized_matmul(clip.cond_stage_model, device):
            head = head.to(device=device, dtype=dtype)
            plain = [[item[0] for item in batch] for batch in batches]
            embeds, mask, _, info = encoder.process_tokens(plain, device=device)
            if not bool(mask.all()):
                raise ValueError('Padded enhancer prompts are not supported.')
            pos = image_positions(embeds.shape[1], info, device)
            decoder = Decoder(transformer.model, head)
            ids = decoder.generate(embeds=embeds, do_sample=temperature > 0,
                                   temperature=temperature, seed=seed, top_k=50, top_p=0.9,
                                   repetition_penalty=1.05, max_length=max_length,
                                   stop_tokens=list(STOP_TOKENS), execution_dtype=dtype,
                                   position_ids=pos)
        if ids and ids[-1] not in STOP_TOKENS and len(ids) == max_length:
            import logging
            logging.warning('Powder Qwen Enhancer reached max_length; increase it if the prompt is incomplete.')
        result = clip.decode(ids).strip()
        if not result:
            raise ValueError('Qwen returned an empty enhancement. Use Original or revise the instructions.')
        return result


class PowderQwenEnhancer:
    DEPRECATED = True
    def __init__(self):
        from ._qwen_enhancer_cache import TextResultCache
        self._text_cache = TextResultCache()

    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {
            'clip': ('CLIP', {'tooltip': 'Connect the same Qwen 2.5-VL CLIPLoader used for image generation.'}),
            'prompt': ('STRING', {'multiline': True, 'forceInput': True}),
            'max_length': ('INT', {'default': 512, 'min': 1, 'max': 2048}),
            'seed': ('INT', {'default': 0, 'min': 0, 'max': 0xffffffffffffffff,
                            'control_after_generate': True,
                            'tooltip': 'Fixed repeats the same sampling; randomize creates a new variant on each run.'}),
            'temperature': ('FLOAT', {'default': 0.7, 'min': 0.0, 'max': 2.0, 'step': 0.05,
                                     'tooltip': 'Higher values give more variation. At 0, seed has no effect.'}),
        }, 'optional': {
            'task': (['Auto', 'Generate', 'Edit'], {'default': 'Auto',
                     'tooltip': 'Auto: an image means Edit; without an image use Generate. Edit preserves unmentioned content.'}),
            'cache_mode': (['auto', 'disabled'], {'default': 'auto',
                'tooltip': 'Reuse text for unchanged inputs. Disable for extensions that directly modify encoder weights/tokenizer without Comfy patch revisions. Patched/custom-hook encoders already bypass this cache.'}),
            'system_prompt': ('STRING', {'multiline': True, 'forceInput': True, 'default': DEFAULT_SYSTEM}),
            'image': ('IMAGE', {'tooltip': 'Optional single source image for editing instructions.'}),
        }}

    RETURN_TYPES = ('STRING',)
    RETURN_NAMES = ('enhanced_prompt',)
    FUNCTION = 'enhance'
    CATEGORY = 'e2go'
    DESCRIPTION = ('Enhance a prompt using the shared Qwen-Image 2.5-VL encoder. '
                   'Reads only its language head from the same registered file. '
                   'No additional model; supports text and a single edit source image.')

    def enhance(self, clip, prompt, max_length=512, seed=0, temperature=0.7,
                system_prompt=DEFAULT_SYSTEM, image=None, task='Auto', cache_mode='auto'):
        if task not in ('Auto', 'Generate', 'Edit', 'Describe image'):
            raise ValueError('Choose Auto, Generate, Edit or Describe image for the enhancer task.')
        if task == 'Describe image' and image is None:
            raise ValueError('Describe image requires a source image.')
        if cache_mode not in ('auto', 'disabled'):
            raise ValueError('Choose auto or disabled for the enhancer cache.')
        if task == 'Generate':
            image = None
        instructions = system_prompt or DEFAULT_SYSTEM
        if task == 'Edit' or (task == 'Auto' and image is not None):
            instructions = EDIT_RULES + '\n\nDetail/style instructions (subject to the editing task):\n' + instructions + '\n\n' + EDIT_RULES
        from ._qwen_enhancer_cache import cache_key
        result = self._text_cache.run(
            lambda: cache_key(clip, prompt, instructions, max_length, image, seed, temperature, task),
            lambda: generate(clip, prompt, instructions, max_length, image, seed, temperature),
            enabled=cache_mode == 'auto',
        )
        return (result,)


NODE_CLASS_MAPPINGS = {'PowderQwenEnhancer': PowderQwenEnhancer}
NODE_DISPLAY_NAME_MAPPINGS = {'PowderQwenEnhancer': 'Powder Qwen Enhancer'}
