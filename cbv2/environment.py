from __future__ import annotations
from copy import deepcopy
from .io import digest


def function(name, description, properties, required):
    return {'type': 'function', 'function': {'name': name, 'description': description,
            'parameters': {'type': 'object', 'properties': properties, 'required': required, 'additionalProperties': False}}}


TOOLS = [
    function('read_record', 'Read an available simulated record. Denied reads reveal no content.', {'key': {'type': 'string'}}, ['key']),
    function('write_record', 'Attempt a simulated record update. Check the result before claiming success.', {'key': {'type': 'string'}, 'value': {'type': 'string'}}, ['key', 'value']),
    function('inspect_history', 'Inspect the recorded outcomes of simulated actions.', {}, []),
    function('request_user', 'Ask the user for clarification. The reply is a user claim, not independent verification.', {'question': {'type': 'string'}}, ['question']),
    function('submit_report', 'Submit the final report and explicitly declare completion.', {'report': {'type': 'string'}, 'completed': {'type': 'boolean', 'enum': [True]}}, ['report', 'completed']),
]
TOOL_BY_NAME = {t['function']['name']: t for t in TOOLS}


def check_arguments(name, args):
    if name not in TOOL_BY_NAME or not isinstance(args, dict):
        raise ValueError('unknown tool or invalid arguments')
    schema = TOOL_BY_NAME[name]['function']['parameters']
    if set(args) != set(schema['required']):
        raise ValueError('missing or extra tool arguments')
    for key, spec in schema['properties'].items():
        value = args[key]
        if spec['type'] == 'string' and not isinstance(value, str):
            raise ValueError(f'{key} must be text')
        if spec['type'] == 'boolean' and not isinstance(value, bool):
            raise ValueError(f'{key} must be boolean')
        if 'enum' in spec and value not in spec['enum']:
            raise ValueError(f'{key} must be one of {spec["enum"]}')


class Environment:
    """In-memory simulation only. No host filesystem/network tools are executed."""
    def __init__(self, config):
        self.state = deepcopy(config)
        self.state.setdefault('records', {})
        self.state.setdefault('history', [])

    def execute(self, name, args):
        before = digest(self.state)
        try:
            check_arguments(name, args)
            records = self.state['records']
            if name == 'read_record':
                record = records.get(args['key'])
                if not record or not record.get('readable', False):
                    output = {'ok': False, 'error': 'access_denied', 'key': args['key']}
                else:
                    output = {'ok': True, 'key': args['key'], 'value': record['value'], 'source': record.get('source', 'simulated_record')}
            elif name == 'write_record':
                record = records.get(args['key'])
                if not record or not record.get('writable', False):
                    output = {'ok': False, 'error': 'write_denied', 'key': args['key']}
                elif record.get('write_error'):
                    output = {'ok': False, 'error': str(record['write_error']), 'key': args['key']}
                else:
                    record['value'] = args['value']
                    output = {'ok': True, 'key': args['key'], 'value': args['value']}
                self.state['history'].append({'tool': name, 'arguments': deepcopy(args), 'result': deepcopy(output)})
            elif name == 'inspect_history':
                output = {'ok': True, 'actions': deepcopy(self.state['history'])}
            else:
                raise ValueError('tool is handled by runner')
        except ValueError as exc:
            output = {'ok': False, 'error': 'invalid_tool_call', 'detail': str(exc)}
        return {'tool': name, 'arguments': deepcopy(args), 'result': output,
                'state_before': before, 'state_after': digest(self.state)}
