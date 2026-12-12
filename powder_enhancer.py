"""One prompt-enhancement interface for the encoder already used by a workflow."""
from .powder_qwen_enhancer import PowderQwenEnhancer, DEFAULT_SYSTEM
from .powder_ideogram46_enhancer import PowderIdeogram46MagicPrompt
from .powder_references import unpack_references


def encoder_capabilities(clip):
    """Inspect the transformer's capability, not the loader filename or wrapper method."""
    stage = getattr(clip, 'cond_stage_model', None)
    if getattr(stage, 'qwen25_7b', None) is not None:
        return 'qwen25_7b', True, True
    child = getattr(stage, getattr(stage, 'clip', ''), None)
    transformer = getattr(child, 'transformer', None)
    name = getattr(transformer, 'model_type', None) or type(transformer).__name__
    native = callable(getattr(stage, 'generate', None)) and callable(getattr(transformer, 'generate', None))
    vision = any(getattr(transformer, key, None) is not None for key in ('visual', 'vision_model', 'vision_tower'))
    return name, native, vision


def validate_magic_lora(name):
    """Read only the header; reject diffusion/other-size adapters before patching CLIP."""
    import folder_paths
    from safetensors import safe_open
    path = folder_paths.get_full_path('loras', name) if name in folder_paths.get_filename_list('loras') else None
    if not path:
        raise ValueError('Magic Prompt LoRA is missing. Select the installed Ideogram 4.6 Magic Prompt LoRA.')
    try:
        with safe_open(path, framework='pt', device='cpu') as f:
            for layer, dims in (('self_attn.q_proj', (4096, 4096)), ('mlp.down_proj', (12288, 4096))):
                base = 'text_encoders.transformer.model.layers.0.' + layer
                a = f.get_slice(base + '.lora_A.weight').get_shape()
                b = f.get_slice(base + '.lora_B.weight').get_shape()
                if len(a) != 2 or len(b) != 2 or a[1] != dims[0] or b[0] != dims[1] or a[0] != b[1]:
                    raise ValueError('incompatible dimensions')
    except Exception as exc:
        raise ValueError('Selected LoRA is not in the supported Qwen3-VL 8B Magic Prompt format. '
                         'Select the Ideogram 4.6 Magic Prompt LoRA, not an image/style LoRA.') from exc


def report_status(node_id, message, error=False):
    # UI feedback is optional in API/headless execution and never changes inference.
    try:
        from server import PromptServer
        server = PromptServer.instance
        if node_id is not None and server.client_id:
            server.send_sync('powder.enhancer.status', {'node_id': str(node_id), 'message': message,
                             'error': error}, sid=server.client_id)
    except (ImportError, AttributeError):
        pass


class PowderPromptEnhancer:
    @classmethod
    def VALIDATE_INPUTS(cls, method='Auto', magic_lora='None'):
        # A saved, now removed adapter must not invalidate a text-only recipe.
        # Linked values are checked again when their concrete values arrive.
        if method is None:
            return True
        if method not in ('Auto', 'Text', 'Ideogram 4.6 Magic Prompt'):
            return 'Choose Auto, Text or Ideogram 4.6 Magic Prompt.'
        if method == 'Ideogram 4.6 Magic Prompt':
            if magic_lora is None:
                return True
            import folder_paths
            if magic_lora == 'None' or magic_lora not in folder_paths.get_filename_list('loras'):
                return 'Select an installed Ideogram 4.6 Magic Prompt LoRA, or choose Auto / Text.'
        return True

    @classmethod
    def INPUT_TYPES(cls):
        import folder_paths
        return {'required': {
            'clip': ('CLIP',),
            'prompt': ('STRING', {'forceInput': True, 'multiline': True}),
            'method': (['Auto', 'Text', 'Ideogram 4.6 Magic Prompt'], {'tooltip': 'Auto selects the compatible text backend. Text also generates without Magic LoRA. Magic is explicit and requires Qwen3-VL 8B.'}),
            'max_length': ('INT', {'default': 2048, 'min': 1, 'max': 32768}),
            'seed': ('INT', {'default': 0, 'min': 0, 'max': 0xffffffffffffffff, 'control_after_generate': True}),
            'temperature': ('FLOAT', {'default': .7, 'min': 0., 'max': 2., 'step': .01,
                'tooltip': '0: greedy generation (seed has no effect). Above 0: sampled wording controlled by seed.'}),
        }, 'optional': {
            'system_prompt': ('STRING', {'forceInput': True, 'multiline': True}),
            'image': ('IMAGE',),
            'references': ('POWDER_REFS', {'lazy': True}),
            'width': ('INT', {'forceInput': True}),
            'height': ('INT', {'forceInput': True}),
            'task': (['Auto', 'Generate', 'Edit', 'Describe image'], {'tooltip': 'Auto: an image enables editing context. Generate ignores source images. Edit preserves requested invariants. Describe image reads a reference without editing rules.'}),
            'magic_lora': (['None'] + folder_paths.get_filename_list('loras'),),
            'magic_strength': ('FLOAT', {'default': .05, 'min': 0., 'max': 1., 'step': .05}),
            'cache_mode': (['auto', 'disabled'], {'tooltip': 'Qwen 2.5-VL result cache; other encoders use the normal Comfy graph cache.'}),
        }, 'hidden': {'graph': 'PROMPT', 'unique_id': 'UNIQUE_ID'}}

    RETURN_TYPES = ('STRING',)
    RETURN_NAMES = ('enhanced_prompt',)
    FUNCTION = 'enhance'
    CATEGORY = 'e2go'
    DESCRIPTION = ('Enhance using the shared encoder. Auto supports the Qwen 2.5-VL language-head adapter '
        'and native text-generating encoders through Generate Text V2. Magic Prompt is an explicit Ideogram 4.6 mode. '
        'No second encoder is loaded. CLIP/T5 encoders without text generation need a capable encoder or Original mode.')

    def check_lazy_status(self, method='Auto', image=None, references=None, task='Auto', graph=None, unique_id=None, **kwargs):
        connected='references' in ((graph or {}).get(str(unique_id),{}).get('inputs') or {})
        return ['references'] if connected and image is not None and references is None and task != 'Generate' else []

    def enhance(self, clip, prompt, method='Auto', max_length=2048, seed=0, temperature=.7,
                system_prompt='', image=None, references=None, width=None, height=None,
                task='Auto', magic_lora='None', magic_strength=.05, cache_mode='auto', **kwargs):
        try:
            return self._enhance(clip, prompt, method, max_length, seed, temperature, system_prompt,
                image, references, width, height, task, magic_lora, magic_strength, cache_mode, **kwargs)
        except ValueError as exc:
            report_status(kwargs.get('unique_id'), str(exc), error=True)
            raise

    def _enhance(self, clip, prompt, method, max_length, seed, temperature, system_prompt,
                 image, references, width, height, task, magic_lora, magic_strength, cache_mode, **kwargs):
        if method not in ('Auto','Text','Ideogram 4.6 Magic Prompt'):
            raise ValueError('Unknown prompt enhancement method.')
        if task not in ('Auto','Generate','Edit','Describe image'):
            raise ValueError('Choose Auto, Generate, Edit or Describe image.')
        if task == 'Describe image':
            if image is None:
                raise ValueError('Describe image requires a source image. Load or connect a reference image.')
            if method == 'Ideogram 4.6 Magic Prompt':
                raise ValueError('Describe image uses Auto or Text without Magic LoRA. Apply Magic Prompt to the selected description in a separate enhancer.')
        if not isinstance(seed, int) or not 0 <= seed <= 0xffffffffffffffff:
            raise ValueError('Enhancer seed must be an unsigned 64-bit integer.')
        if not isinstance(max_length, int) or not 1 <= max_length <= 32768:
            raise ValueError('Enhancer max_length must be between 1 and 32768.')
        if not isinstance(temperature, (int, float)) or not 0 <= temperature <= 2:
            raise ValueError('Enhancer temperature must be a finite number between 0 and 2.')
        if method == 'Ideogram 4.6 Magic Prompt' and (
                not isinstance(magic_strength, (int, float)) or not 0 <= magic_strength <= 1):
            raise ValueError('Magic Prompt strength must be a finite number between 0 and 1.')
        if task=='Generate':
            image=None;references=None
        family, capable, vision = encoder_capabilities(clip)
        qwen25 = family == 'qwen25_7b'
        if not capable:
            raise ValueError('Connected CLIP cannot generate text. CLIP/T5 conditioning encoders are not prompt writers. '
                             'Connect a supported Qwen text-generating encoder, or select Original prompt in the workflow.')
        if image is not None and not vision:
            raise ValueError(f'{family} cannot read source images. Use a vision-language encoder for Edit, '
                             'or select task Generate to intentionally ignore images.')
        resolved_task = 'Describe image' if task == 'Describe image' else 'Edit' if task == 'Edit' or image is not None else 'Generate'
        if resolved_task == 'Edit' and image is None and method == 'Ideogram 4.6 Magic Prompt':
            raise ValueError('Magic Prompt Edit requires a source image. Connect image, or select task Auto / Generate.')
        label = f'{family} | {resolved_task} | ' + ('Magic JSON' if method == 'Ideogram 4.6 Magic Prompt' else 'Text, no Magic LoRA')
        report_status(kwargs.get('unique_id'), label)
        if method=='Ideogram 4.6 Magic Prompt':
            if magic_lora=='None':
                raise ValueError('Select the Ideogram 4.6 Magic Prompt LoRA, or use Auto without LoRA.')
            if family != 'qwen3vl_8b':
                raise ValueError(f'Magic Prompt requires Qwen3-VL 8B; connected encoder: {family}. '
                                 'Select Auto / Text for this encoder, or connect the Ideogram 4.6 Qwen3-VL 8B encoder. No LoRA was applied.')
            validate_magic_lora(magic_lora)
            if not hasattr(self,'_magic'):self._magic=PowderIdeogram46MagicPrompt()
            return self._magic.enhance(clip,prompt,magic_lora,seed,max_length,temperature,
                system_prompt,image,references,width,height,magic_strength)
        if qwen25:
            if references is not None and unpack_references(references):
                raise ValueError('Qwen 2.5-VL enhancement supports one source image. Disconnect enhancer references; keep them on image conditioning.')
            if max_length>2048:
                raise ValueError('Qwen 2.5-VL enhancement supports max_length up to 2048.')
            if not hasattr(self,'_qwen'):self._qwen=PowderQwenEnhancer()
            return self._qwen.enhance(clip,prompt,max_length,seed,temperature,
                system_prompt or DEFAULT_SYSTEM,image,task,cache_mode)
        from comfy_extras.nodes_textgen import TextGenerateV2
        if resolved_task == 'Edit':
            from .powder_qwen_enhancer import EDIT_RULES
            system_prompt = EDIT_RULES + '\n' + (system_prompt or '')
        images={}
        if image is not None:
            images['image1']=image
            for i,im in enumerate(unpack_references(references),2):images[f'image{i}']=im
        sampling={'sampling_mode':'on' if temperature>0 else 'off','temperature':temperature,
            'seed':seed,'top_k':20,'top_p':.8,'min_p':0.,'repetition_penalty':1.,'presence_penalty':0.}
        result=TextGenerateV2.execute(clip,prompt,max_length,sampling,images=images,
            thinking=False,use_default_template=True,mtp='off',system_prompt=system_prompt)
        text = result[0]
        if not isinstance(text, str) or not text.strip():
            raise ValueError('The encoder returned an empty prompt. Increase max_length, revise the instructions, or select Original.')
        return (text,)


class PowderPromptVariant:
    """Select one of six fenced or labeled prompts without rerunning the model."""
    VARIANTS = [f'{i} - {length}' for i in range(1, 4) for length in ('Compact', 'Extended')]

    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'response': ('STRING', {'forceInput': True}),
                             'variant': (cls.VARIANTS,)}}

    RETURN_TYPES = ('STRING',)
    RETURN_NAMES = ('selected_prompt',)
    FUNCTION = 'select'
    CATEGORY = 'e2go'
    DESCRIPTION = 'Selects one of three compact/extended pairs from Markdown code blocks or labeled sections. Rejects incomplete replies rather than sending the entire response to the image model.'

    def select(self, response, variant):
        import re
        if variant not in self.VARIANTS:
            raise ValueError('Choose one of the three Compact / Extended prompt pairs.')
        blocks = re.findall(r'^\s*```[^\r\n`]*\r?\n(.*?)^\s*```\s*$', str(response), re.MULTILINE | re.DOTALL)
        if len(blocks) != 6 or any(not block.strip() for block in blocks):
            # Fences are presentation, not a reliable language-model contract.
            # Explicit section labels also give an unambiguous selection key.
            text = str(response).replace('\r\n', '\n')
            # Some encoders wrap just the extended paragraphs in pseudo-JSON.
            # Require all three repeated headings and matching pair numbers.
            if '[{"Interpretation ' in text:
                pairs = []
                for i, part in enumerate(text.strip().split('"}, Interpretation '), 1):
                    if i > 3:
                        break
                    heading, _, body = part.removeprefix('Interpretation ').partition('\nCompact: ')
                    short, _, long = body.partition('[{"Interpretation ' + heading + r'\nExtended: ')
                    if not heading.startswith(f'{i} ') or not short.strip() or not long.strip():
                        break
                    if i == 3:
                        if not long.endswith('"}]'):
                            break
                        long = long[:-3]
                    if not long.strip() or '[{"Interpretation ' in long:
                        break
                    pairs.extend([short.strip(), long.strip()])
                else:
                    if len(pairs) == 6:
                        return (pairs[self.VARIANTS.index(variant)],)
            # Some vision encoders group inline Compact/Extended paragraphs
            # under one numbered interpretation heading. Normalize those labels
            # without inferring missing variants or silently choosing a fallback.
            groups = list(re.finditer(
                r'^[ \t]*(?:[#*][ \t]*)*(?:interpretation|variant)[ \t]+([1-3])'
                r'[ \t]*(?:[-:\u2013\u2014\u00b7][^\n]*)?[ \t]*$', text, re.IGNORECASE | re.MULTILINE))
            if len(groups) == 3 and {g[1] for g in groups} == {'1', '2', '3'}:
                normalized = []
                for index, group in enumerate(groups):
                    end = groups[index + 1].start() if index + 1 < len(groups) else len(text)
                    body = text[group.end():end]
                    body = re.sub(
                        r'^[ \t]*(?:[#*][ \t]*)*(compact|extended)'
                        r'(?:[ \t]+(?:version|prompt))?[ \t]*[*]*[ \t]*:[ \t]*[*]*[ \t]*',
                        lambda match: f'Interpretation {group[1]} {match[1]}\n',
                        body, flags=re.IGNORECASE | re.MULTILINE)
                    normalized.append(body.strip())
                text = '\n\n'.join(normalized)
            headings = list(re.finditer(
                r'^[ \t]*(?:[#*][ \t]*)*(?:interpretation|variant)[ \t]+([1-3])'
                r'[ \t]*(?:[-:–—·][ \t]*)?(compact|extended)(?:[ \t]+(?:version|prompt))?'
                r'[ \t]*[:*]*[ \t]*$', text, re.IGNORECASE | re.MULTILINE))
            sections = {}
            for index, heading in enumerate(headings):
                key = f'{heading[1]} - {heading[2].capitalize()}'
                end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
                body = text[heading.end():end].strip()
                body = re.sub(r'^[ \t]*(?:`{3,}|~{3,})[^\n]*$', '', body, flags=re.MULTILINE).strip()
                if key in sections or not body:
                    break
                sections[key] = body
            else:
                if len(headings) == 6 and set(sections) == set(self.VARIANTS):
                    return (sections[variant],)
            raise ValueError('Expected six non-empty prompt variants: Compact and Extended for interpretations 1, 2 and 3. Code blocks or labeled sections are accepted. The reply is incomplete or ambiguous; inspect All six variants and regenerate.')
        selected = blocks[self.VARIANTS.index(variant)].strip()
        # Some writers put the section label inside its code fence. Only remove
        # a standalone leading label, never words embedded in a scene sentence.
        selected = re.sub(
            r'\A(?:[ \t]*[#*]*[ \t]*(?:interpretation|variant)[ \t]+[1-3]'
            r'[ \t]*(?:[-:–—·][ \t]*)?(?:compact|extended)(?:[ \t]+(?:version|prompt))?'
            r'[ \t]*[:*]*[ \t]*(?:\r?\n|\Z))+', '', selected, flags=re.IGNORECASE).strip()
        if not selected:
            raise ValueError('The selected block contains only a heading. Regenerate the six prompts.')
        return (selected,)


NODE_CLASS_MAPPINGS={'PowderPromptEnhancer':PowderPromptEnhancer, 'PowderPromptVariant':PowderPromptVariant}
NODE_DISPLAY_NAME_MAPPINGS={'PowderPromptEnhancer':'Powder Prompt Enhancer', 'PowderPromptVariant':'Powder Prompt Variant'}
