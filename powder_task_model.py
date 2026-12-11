"""Select model weights from the downstream Image Conditioning task."""

from .powder_enhancer_context import consumer_mode


def stamp_task_models(graph):
    if not isinstance(graph, dict):
        return
    for node_id, node in graph.items():
        if isinstance(node, dict) and node.get('class_type') == 'PowderTaskModel':
            try:
                mode = consumer_mode(graph, node_id)
            except ValueError:
                mode = ''
            node.setdefault('inputs', {})['consumer_mode'] = mode


class PowderTaskModel:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            'required': {'generation_model': ('MODEL', {'lazy': True}),
                         'edit_model': ('MODEL', {'lazy': True})},
            'optional': {'consumer_mode': ('STRING', {'default': ''})},
            'hidden': {'graph': 'PROMPT', 'unique_id': 'UNIQUE_ID'},
        }

    RETURN_TYPES = ('MODEL', 'BOOLEAN')
    RETURN_NAMES = ('model', 'native_edit')
    FUNCTION = 'route'
    CATEGORY = 'e2go'
    DESCRIPTION = ('Follows the downstream Powder Image Conditioning mode. '
                   'Edit (native) selects edit weights and native encoding; '
                   'other modes select generation weights. Only the selected model is loaded.')

    @classmethod
    def IS_CHANGED(cls, graph=None, unique_id=None, **kwargs):
        return consumer_mode(graph, unique_id)

    def check_lazy_status(self, generation_model=None, edit_model=None,
                          graph=None, unique_id=None, **kwargs):
        native = consumer_mode(graph, unique_id) == 'Edit (native)'
        name, model = ('edit_model', edit_model) if native else ('generation_model', generation_model)
        return [name] if model is None else []

    def route(self, generation_model=None, edit_model=None, graph=None, unique_id=None, **kwargs):
        native = consumer_mode(graph, unique_id) == 'Edit (native)'
        model = edit_model if native else generation_model
        if model is None:
            raise ValueError('Task Model: connect the model required by Image Conditioning mode.')
        return model, native


NODE_CLASS_MAPPINGS = {'PowderTaskModel': PowderTaskModel}
NODE_DISPLAY_NAME_MAPPINGS = {'PowderTaskModel': 'Powder Task Model'}
