"""Native Snapback, guarded against comparing a rendered crop to a full frame."""


def has_stitch_geometry(stitch):
    """Full-frame masked compositing is safe; crop/trim/cover is not."""
    if not isinstance(stitch, dict) or not stitch.get('active'):
        return False
    if stitch.get('cover'):
        return True
    try:
        source = stitch['source']
        h, w = source.shape[1:3]
        bbox = tuple(stitch['bbox'])
        size = tuple(stitch['crop_size'])
        return bbox != (0, 0, w, h) or size != (w, h)
    except (KeyError, AttributeError, TypeError, ValueError) as exc:
        raise ValueError('Ideogram 4.6 Snapback: invalid stitch context; connect Image Conditioning stitch directly.') from exc


class PowderIdeogram46Snapback:
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {
            'image': ('IMAGE',), 'reference': ('IMAGE',),
            'change_threshold': ('FLOAT', {'default': 15., 'min': 0., 'max': 255., 'step': 1.}),
            'blur': ('FLOAT', {'default': 8., 'min': 0., 'max': 64., 'step': 1.}),
            'feather': ('FLOAT', {'default': 60., 'min': 0., 'max': 512., 'step': 1.}),
            'shade_match': ('BOOLEAN', {'default': True}),
        }, 'optional': {'mask': ('MASK',), 'stitch': ('POWDER_STITCH', {
            'tooltip': 'Connect Image Conditioning stitch here and to Canvas Review. Crops and size restoration bypass Snapback so a crop is never compared to the full source.'})}}

    RETURN_TYPES = ('IMAGE',)
    RETURN_NAMES = ('image',)
    FUNCTION = 'apply'
    CATEGORY = 'e2go'
    DESCRIPTION = ('Ideogram 4.6 native Snapback for whole-frame edits. Automatically bypasses cropped or '
                   'trimmed renders when stitch is connected. Canvas Review still restores the masked background. '
                   'Ctrl+B bypasses Snapback for subtle global restyling.')

    def apply(self, image, reference, change_threshold=15., blur=8., feather=60.,
              shade_match=True, mask=None, stitch=None):
        if has_stitch_geometry(stitch):
            return (image,)
        from comfy_extras.nodes_ideogram4 import Ideogram46Snapback
        # Native Snapback shares reference[0] across every frame. Match source
        # batches cyclically, as Powder Image Conditioning does, when supplied.
        if reference.shape[0] == 1:
            if mask is not None and mask.shape[0] > 1 and mask.shape[0] != image.shape[0]:
                import torch
                mask = mask[torch.arange(image.shape[0], device=mask.device) % mask.shape[0]]
            return (Ideogram46Snapback.execute(image, reference, change_threshold, blur,
                                             feather, shade_match, mask=mask)[0],)
        import torch
        frames = []
        for i in range(image.shape[0]):
            ref = reference[i % reference.shape[0]:i % reference.shape[0] + 1]
            m = None if mask is None else mask[i % mask.shape[0]:i % mask.shape[0] + 1]
            frames.append(Ideogram46Snapback.execute(image[i:i+1], ref, change_threshold,
                          blur, feather, shade_match, mask=m)[0])
        return (torch.cat(frames),)


NODE_CLASS_MAPPINGS = {'PowderIdeogram46Snapback': PowderIdeogram46Snapback}
NODE_DISPLAY_NAME_MAPPINGS = {'PowderIdeogram46Snapback': 'Powder Ideogram 4.6 Snapback'}
