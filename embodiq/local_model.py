"""Client for a local language model runtime (ADR 0005).

The runtime is any OpenAI-compatible chat server on this machine, such as llama.cpp `llama-server` or
Ollama. The client only talks to loopback HTTP: a hosted model API cannot be configured. One bounded
request per call, no retries, no redirects, size limits on both directions.
"""
from dataclasses import dataclass, field
import http.client
import json
import os
import socket
import time
from urllib.parse import urlsplit

LOOPBACK = ('127.0.0.1', 'localhost', '::1')
# Ollama's default port; start llama-server with --port 11434 to use the same default.
DEFAULT_URL = 'http://127.0.0.1:11434/v1'
REQUEST_LIMIT, RESPONSE_LIMIT = 1048576, 262144
LOAD_TIMEOUT = 180  # first load of a model file; about 8 s warm-cache on an Apple M4, much longer from a cold disk


@dataclass(frozen=True)
class ModelProfile:
    """One selectable language model and the file the setup command downloads."""
    id: str
    title: str
    served_name: str  # the name the runtime serves it under (llama-server --alias, ollama create)
    repo: str
    file: str
    size: int
    sha256: str
    license: str = 'Apache-2.0'
    # Thinking off. llama.cpp reads chat_template_kwargs; Ollama ignores it (and `think`) on /v1 and turns
    # Gemma's thinking off only for reasoning_effort "none". Each runtime ignores the other's field.
    options: dict = field(default_factory=lambda: {'reasoning_effort': 'none',
                                                   'chat_template_kwargs': {'enable_thinking': False}})


MODELS = {profile.id: profile for profile in (
    ModelProfile('gemma-4-e4b', 'Gemma 4 E4B instruction-tuned, 4-bit QAT', 'gemma-4-e4b-it-q4_0',
                 'google/gemma-4-E4B-it-qat-q4_0-gguf', 'gemma-4-E4B_q4_0-it.gguf', 5154941280,
                 '676c35070db6dbe52f93e9c864ee0fba4eddea94b9c875d9cb10daff453fbaee'),
    ModelProfile('qwen3-4b-instruct-2507', 'Qwen3-4B-Instruct-2507, 4-bit Q4_K_M', 'qwen3-4b-instruct-2507-q4_k_m',
                 'unsloth/Qwen3-4B-Instruct-2507-GGUF', 'Qwen3-4B-Instruct-2507-Q4_K_M.gguf', 2497281120,
                 '3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597'),
)}
DEFAULT_MODEL = 'gemma-4-e4b'


class LocalModelError(ValueError):
    """Safe, application-owned error text; never a raw runtime body."""


def profile(model_id):
    if model_id not in MODELS:
        raise ValueError(f"Unknown local model {model_id!r}; choose one of: {', '.join(MODELS)}")
    return MODELS[model_id]


# Requests the runtime answers at once. Ollama's default (OLLAMA_NUM_PARALLEL=1) answers one at a time: a second
# request waits inside the runtime, and that wait would count against its request time-out. With one slot the
# investigator queues it instead, before the request starts (owner decision 2026-11-22).
DEFAULT_CONCURRENCY, MAX_CONCURRENCY = 1, 4


def settings(environ=os.environ):
    """Runtime URL, model profile and concurrency from configuration (EMBODIQ_MODEL_URL, EMBODIQ_MODEL,
    EMBODIQ_MODEL_CONCURRENCY: requests the runtime answers at once, 1..4, default 1)."""
    raw = environ.get('EMBODIQ_MODEL_CONCURRENCY') or str(DEFAULT_CONCURRENCY)
    if not raw.isdigit() or not 1 <= int(raw) <= MAX_CONCURRENCY:
        raise ValueError(f'EMBODIQ_MODEL_CONCURRENCY must be a whole number from 1 to {MAX_CONCURRENCY}')
    return {'base_url': environ.get('EMBODIQ_MODEL_URL') or DEFAULT_URL,
            'model': environ.get('EMBODIQ_MODEL') or DEFAULT_MODEL, 'max_concurrent': int(raw)}


def loopback_url(base_url):
    parsed = urlsplit(base_url)
    try:
        parsed.port
    except ValueError:
        raise ValueError('Local model URL has an invalid port')
    if (parsed.scheme != 'http' or parsed.hostname not in LOOPBACK or parsed.username or parsed.password
            or parsed.query or parsed.fragment):
        raise ValueError('Local model URL must be loopback HTTP on this machine, such as ' + DEFAULT_URL)
    return base_url.rstrip('/')


class LocalModel:
    """One local runtime serving one model profile (a MODELS id or a ModelProfile)."""
    name, environment = 'local_model', 'local_runtime'

    def __init__(self, base_url=DEFAULT_URL, model=DEFAULT_MODEL):
        self.url = loopback_url(base_url)
        self.profile = model if isinstance(model, ModelProfile) else profile(model)
        self.served_name = self.profile.served_name
        self.title = self.profile.title

    def chat(self, messages, *, timeout, tools=None, schema=None, max_tokens=2400):
        """Ask the model once. Returns {'content', 'tool_calls': [{'id','name','arguments'}], 'finish_reason'}.

        `schema` constrains the answer to a JSON schema (response_format). Hidden reasoning is dropped."""
        payload = {'model': self.served_name, 'messages': messages, 'temperature': 0, 'stream': False,
                   'max_tokens': max_tokens, **self.profile.options}
        if tools:
            payload.update(tools=tools, tool_choice='auto', parallel_tool_calls=False)
        if schema:
            payload['response_format'] = {'type': 'json_schema',
                                          'json_schema': {'name': schema['name'], 'strict': True, 'schema': schema['schema']}}
        result = self.request('POST', '/chat/completions', payload, timeout)
        try:
            choice, = result['choices']
            message = choice['message']
            content = message.get('content')
            calls = []
            for call in message.get('tool_calls') or []:
                if call.get('type', 'function') != 'function':
                    raise LocalModelError('Forbidden local model output or tool')
                calls.append({'id': call.get('id'), 'name': call['function'].get('name'),
                              'arguments': call['function'].get('arguments')})
            if content is not None and not isinstance(content, str):
                raise TypeError()
            return {'content': content, 'tool_calls': calls, 'finish_reason': choice.get('finish_reason')}
        except LocalModelError:
            raise
        except (KeyError, TypeError, ValueError, AttributeError):
            raise LocalModelError('Malformed local model response')

    def load(self, timeout=LOAD_TIMEOUT):
        """Make the runtime load the model with one 1-token request; returns seconds taken.

        A cold load (5 GB from disk) can outlast an investigation request budget, so callers load first."""
        started = time.monotonic()
        self.chat([{'role': 'user', 'content': 'Reply with OK.'}], timeout=timeout, max_tokens=1)
        return time.monotonic() - started

    def status(self, timeout=3):
        """Is the runtime up, and does it serve this model? Never raises for a missing runtime."""
        try:
            result = self.request('GET', '/models', None, timeout)
            served = [item['id'] for item in result.get('data', []) if isinstance(item, dict) and isinstance(item.get('id'), str)]
        except LocalModelError as error:
            return {'runtime': 'missing', 'model': 'unknown', 'served': [], 'error': str(error)}
        # Ollama lists a model created without a tag as "<name>:latest" and serves it under the bare name too.
        serves = self.served_name in served or f'{self.served_name}:latest' in served
        return {'runtime': 'ready', 'model': 'ready' if serves else 'missing', 'served': served, 'error': None}

    def request(self, method, path, payload, timeout):
        raw = None if payload is None else json.dumps(payload, separators=(',', ':'), ensure_ascii=False).encode()
        if raw and len(raw) > REQUEST_LIMIT:
            raise LocalModelError('Local model request limit exceeded')
        endpoint = urlsplit(self.url)
        deadline = time.monotonic() + timeout
        def remaining():
            budget = deadline - time.monotonic()
            if budget <= 0:
                raise LocalModelError('Local model request timed out')
            return budget
        connection = http.client.HTTPConnection(endpoint.hostname, endpoint.port or 80, timeout=remaining())
        try:
            connection.connect()
            transport = connection.sock
            transport.settimeout(remaining())
            connection.request(method, endpoint.path + path, body=raw, headers={'Content-Type': 'application/json'})
            transport.settimeout(remaining())
            with connection.getresponse() as response:
                if response.status == 404 and method == 'POST':
                    raise LocalModelError(f'Local model runtime does not serve {self.served_name}; '
                                          'run: uv run python -m embodiq setup-model')
                # Redirects are never followed.
                if not 200 <= response.status < 300:
                    raise LocalModelError('Local model HTTP request failed')
                data = bytearray()
                while not response.isclosed():
                    transport.settimeout(remaining())
                    chunk = response.read1(min(8192, RESPONSE_LIMIT + 1 - len(data)))
                    data.extend(chunk)
                    if len(data) > RESPONSE_LIMIT:
                        raise LocalModelError('Local model response limit exceeded')
                    if not chunk:
                        break
                remaining()
            result = json.loads(data)
            if not isinstance(result, dict):
                raise ValueError()
            return result
        except LocalModelError:
            raise
        except (TimeoutError, socket.timeout):
            raise LocalModelError('Local model request timed out')
        except ConnectionRefusedError:
            raise LocalModelError(f'Local model runtime not reachable at {self.url}; '
                                  'start it, or run: uv run python -m embodiq setup-model')
        except (OSError, http.client.HTTPException):
            raise LocalModelError('Local model connection failed')
        except (ValueError, UnicodeDecodeError):
            raise LocalModelError('Malformed local model response')
        finally:
            connection.close()
