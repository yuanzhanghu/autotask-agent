import os
from typing import Dict, List, Optional, Callable

# Conditional imports
try:
    from xai_sdk import Client
    from xai_sdk.chat import user, system, assistant
    XAI_AVAILABLE = True
except ImportError:
    XAI_AVAILABLE = False
    #print("Warning: xai_sdk not available. XAI functionality disabled.")

try:
    from openai import OpenAI
    OPENAI_AVAILABLE = True
except ImportError:
    OPENAI_AVAILABLE = False
    #print("Warning: openai not available. OpenAI functionality disabled.")

try:
    import google.generativeai as genai
    GEMINI_AVAILABLE = True
except ImportError:
    GEMINI_AVAILABLE = False
    #print("Warning: google-generativeai not available. Gemini functionality disabled.")


class Usage:
    def __init__(self, prompt_tokens: int = 0, completion_tokens: int = 0, reasoning_tokens: int = 0):
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.reasoning_tokens = reasoning_tokens
        self.cached_tokens = 0  # ← ADD THIS
        self.completion_tokens_details = type('CompletionTokensDetails', (), {'reasoning_tokens': reasoning_tokens})()


def askXAIAiChat(api_key: str, model: str, conversation_history: List[Dict[str, str]], cb: Callable, 
                 stream_callback: Optional[Callable] = None,  # New: Partial stream callback
                 base_url: Optional[str] = None, reasoning_effort: str = "high", no_reasoning_content: bool = False) -> None:
    """
    Streams a chat request to XAI API.
    """
    if not XAI_AVAILABLE:
        cb("Error: xai_sdk not available.", usage=None, error=True, end=True)
        return

    client = Client(api_key=api_key)
    chat = client.chat.create(model=model)
    
    # Append messages from conversation history to the chat
    for msg in conversation_history:
        if msg["role"] == "system":
            chat.append(system(msg["content"]))
        elif msg["role"] == "user":
            chat.append(user(msg["content"]))
        elif msg["role"] == "assistant":  # ← ADD THIS
            chat.append(assistant(msg["content"]))

    try:
        start_content = True
        start_reasoning_content = True
        response = None
        partial_buffer = ""  # Buffer for partial chunks to stream_callback
        BUFFER_SIZE = 100  # Buffer ~100 chars before calling stream_callback

        for response, chunk in chat.stream():
            if not no_reasoning_content and hasattr(chunk, 'reasoning_content') and chunk.reasoning_content is not None and len(chunk.reasoning_content) > 0:
                partial_buffer += chunk.reasoning_content
                if start_reasoning_content:
                    partial_buffer = "\n\n########################## reasoning content ##########################\n\n" + partial_buffer
                    start_reasoning_content = False
                if len(partial_buffer) >= BUFFER_SIZE:
                    if stream_callback:
                        stream_callback(partial_buffer, is_reasoning=True)
                    cb(partial_buffer, usage=None, error=False, end=False)  # Also to main cb for full collection
                    partial_buffer = ""
            elif hasattr(chunk, 'content') and chunk.content is not None and len(chunk.content) > 0:
                partial_buffer += chunk.content
                if start_content:
                    partial_buffer = "\n\n########################## content ##########################\n\n" + partial_buffer
                    start_content = False
                if len(partial_buffer) >= BUFFER_SIZE:
                    if stream_callback:
                        stream_callback(partial_buffer, is_reasoning=False)
                    cb(partial_buffer, usage=None, error=False, end=False)
                    partial_buffer = ""
        
        # Flush remaining buffer
        if partial_buffer:
            if stream_callback:
                stream_callback(partial_buffer, is_reasoning=not start_content)
            cb(partial_buffer, usage=None, error=False, end=False)
        
        # Handle usage
        usage = Usage()
        if response and hasattr(response, 'usage'):
            usage = Usage(
                prompt_tokens=getattr(response.usage, 'prompt_tokens', 0),
                completion_tokens=getattr(response.usage, 'completion_tokens', 0),
                reasoning_tokens=getattr(response.usage, 'reasoning_tokens', 0)
            )
        cb("", usage=usage, error=False, end=True)
    except Exception as e:
        cb(f"Error: {str(e)}", usage=None, error=True, end=True)
        if stream_callback:
            stream_callback(f"Error: {str(e)}", is_reasoning=False)


def askOpenAiChat(api_key: str, model: str, conversation_history: List[Dict[str, str]], cb: Callable, 
                  stream_callback: Optional[Callable] = None,
                  base_url: Optional[str] = None, no_reasoning_content: bool = False,
                  cache_ttl: Optional[str] = None) -> None:  # ← ADD cache_ttl parameter
    """
    Streams a chat request to OpenAI API (compatible with ChatGPT models).
    """
    if not OPENAI_AVAILABLE:
        cb("Error: openai library not available.", usage=None, error=True, end=True)
        return

    client = OpenAI(api_key=api_key, base_url=base_url)
    
    messages = []
    for i, msg in enumerate(conversation_history):
        role = msg["role"]
        content = msg["content"]
        
        if role in ["system", "user", "assistant"]:
            # Check if this message should have cache control
            # Apply to first user message or if explicitly marked
            should_cache = (
                cache_ttl and 
                role == "user" and 
                i == 0  # First user message (or you can add other conditions)
            )
            
            if should_cache:
                # Use array format with cache_control
                messages.append({
                    "role": role,
                    "content": [
                        {
                            "type": "text",
                            "text": content,
                            "cache_control": {
                                "type": "ephemeral",
                                "ttl": cache_ttl
                            }
                        }
                    ]
                })
            else:
                # Standard format
                messages.append({"role": role, "content": content})
    
    try:
        # Output-token cap. The API default (often 4096) truncates long
        # write_file tool calls mid-content, so the model emits no tool call and
        # the task silently produces nothing. Hardcoded 128K.
        create_kwargs = dict(
            model=model,
            messages=messages,
            stream=True,
            stream_options={"include_usage": True},
            max_tokens=128000,  # 火山方舟 agent plan rejects > 128000 (was 128*1024)
        )
        stream = client.chat.completions.create(**create_kwargs)
        
        start_content = True
        partial_buffer = ""
        BUFFER_SIZE = 100
        usage_data = None

        for chunk in stream:
            if hasattr(chunk, 'usage') and chunk.usage is not None:
                usage_data = chunk.usage
            
            if chunk.choices and len(chunk.choices) > 0 and chunk.choices[0].delta.content:
                content = chunk.choices[0].delta.content
                partial_buffer += content
                if start_content:
                    partial_buffer = "\n\n########################## content ##########################\n\n" + partial_buffer
                    start_content = False
                if len(partial_buffer) >= BUFFER_SIZE:
                    if stream_callback:
                        stream_callback(partial_buffer, is_reasoning=False)
                    cb(partial_buffer, usage=None, error=False, end=False)
                    partial_buffer = ""
        
        if partial_buffer:
            if stream_callback:
                stream_callback(partial_buffer, is_reasoning=False)
            cb(partial_buffer, usage=None, error=False, end=False)
        
        usage = Usage()
        if usage_data:
            usage = Usage(
                prompt_tokens=getattr(usage_data, 'prompt_tokens', 0),
                completion_tokens=getattr(usage_data, 'completion_tokens', 0),
                reasoning_tokens=getattr(getattr(usage_data, 'completion_tokens_details', None), 'reasoning_tokens', 0)
            )
            if hasattr(usage_data, 'prompt_tokens_details'):
                usage.cached_tokens = getattr(usage_data.prompt_tokens_details, 'cached_tokens', 0)
            
        cb("", usage=usage, error=False, end=True)
    except Exception as e:
        cb(f"Error: {str(e)}", usage=None, error=True, end=True)
        if stream_callback:
            stream_callback(f"Error: {str(e)}", is_reasoning=False)


def askGeminiChat(api_key: str, model: str, conversation_history: List[Dict[str, str]], cb: Callable, 
                  stream_callback: Optional[Callable] = None,  # New: Partial stream callback
                  base_url: Optional[str] = None, no_reasoning_content: bool = False) -> None:
    """
    Streams a chat request to Gemini API.
    """
    if not GEMINI_AVAILABLE:
        cb("Error: google-generativeai library not available.", usage=None, error=True, end=True)
        return

    try:
        genai.configure(api_key=api_key)
        model_instance = genai.GenerativeModel(model)
        
        # Convert conversation history[:-1] to Gemini format (list of dicts with 'role' and 'parts')
        history = []
        system_prompt = ""
        for msg in conversation_history[:-1]:
            role = msg["role"]
            content = msg["content"]
            if role == "system":
                system_prompt += content + "\n"  # Accumulate system prompts to prepend to first user msg
            elif role in ["user", "assistant"]:
                parts = [{"text": content}]
                history.append({"role": "user" if role == "user" else "model", "parts": parts})
        
        chat = model_instance.start_chat(history=history)
        
        # Prepend system prompt to the last user message if any
        last_msg = conversation_history[-1]["content"]
        if system_prompt and conversation_history[-1]["role"] == "user":
            last_msg = system_prompt + last_msg
        
        response = chat.send_message(last_msg, stream=True)
        
        start_content = True
        partial_buffer = ""
        BUFFER_SIZE = 100
        full_response = ""
        
        for chunk in response:
            if chunk.candidates and len(chunk.candidates) > 0:
                candidate = chunk.candidates[0]
                if candidate.content and candidate.content.parts and len(candidate.content.parts) > 0:
                    text_part = candidate.content.parts[0]
                    if hasattr(text_part, 'text') and text_part.text:
                        content = text_part.text
                        partial_buffer += content
                        full_response += content
                        if start_content:
                            partial_buffer = "\n\n########################## content ##########################\n\n" + partial_buffer
                            start_content = False
                        if len(partial_buffer) >= BUFFER_SIZE:
                            if stream_callback:
                                stream_callback(partial_buffer, is_reasoning=False)
                            cb(partial_buffer, usage=None, error=False, end=False)
                            partial_buffer = ""
        
        # Flush remaining buffer
        if partial_buffer:
            if stream_callback:
                stream_callback(partial_buffer, is_reasoning=False)
            cb(partial_buffer, usage=None, error=False, end=False)
        
        # Usage via model.count_tokens (approximate for streaming)
        prompt_str = ' '.join([msg["content"] for msg in conversation_history if msg["role"] != "system"])
        prompt_tokens_obj = model_instance.count_tokens(prompt_str)
        completion_tokens_obj = model_instance.count_tokens(full_response)
        usage = Usage(
            prompt_tokens=prompt_tokens_obj.total_tokens if hasattr(prompt_tokens_obj, 'total_tokens') else 0,
            completion_tokens=completion_tokens_obj.total_tokens if hasattr(completion_tokens_obj, 'total_tokens') else 0,
            reasoning_tokens=0
        )
        cb("", usage=usage, error=False, end=True)
        
    except Exception as e:
        cb(f"Error: {str(e)}", usage=None, error=True, end=True)
        if stream_callback:
            stream_callback(f"Error: {str(e)}", is_reasoning=False)
def get_ai_response(conversation_history: List[Dict[str, str]], stream_callback: Optional[Callable] = None,
                    no_reasoning_content: bool = False) -> tuple[bool, str, Optional[Usage]]:
    """
    Gets AI response using environment variables to determine vendor, key, base_url, and model.
    Now returns (error_flag, response_text, usage_obj).
    """
    vendor = os.getenv('AI_VENDOR', 'openai').lower()
    api_key = os.getenv('AI_API_KEY')
    base_url = os.getenv('AI_BASE_URL')
    model = os.getenv('AI_MODEL_NAME', 'gpt-3.5-turbo' if vendor == 'openai' else 'grok-beta' if vendor == 'xai' else 'models/gemini-2.5-flash')
    
    if not api_key:
        return True, "Error: AI_API_KEY environment variable is required.", None
    
    if vendor == 'xai' and not XAI_AVAILABLE:
        return True, "Error: xai_sdk not available for XAI vendor.", None
    elif vendor == 'openai' and not OPENAI_AVAILABLE:
        return True, "Error: openai library not available for OpenAI vendor.", None
    elif vendor == 'gemini' and not GEMINI_AVAILABLE:
        return True, "Error: google-generativeai library not available for Gemini vendor.", None
    
    result = {'text': [], 'error': False, 'error_message': '', 'usage': None}  # Add usage storage
    
    def callback(text: str, usage: Optional[Usage] = None, error: bool = False, end: bool = False):
        if error:
            result['error'] = True
            result['error_message'] = text
            if stream_callback:
                stream_callback(text, is_reasoning=False)
        elif not end:
            result['text'].append(text)
        elif end and usage:
            result['usage'] = usage  # Store usage when end=True
    
    if vendor == 'xai':
        askXAIAiChat(api_key, model, conversation_history, callback, stream_callback=stream_callback,
                     base_url=base_url, reasoning_effort="high", no_reasoning_content=no_reasoning_content)
    elif vendor == 'openai':
        askOpenAiChat(api_key, model, conversation_history, callback, stream_callback=stream_callback,
                      base_url=base_url, no_reasoning_content=no_reasoning_content)
    elif vendor == 'gemini':
        askGeminiChat(api_key, model, conversation_history, callback, stream_callback=stream_callback,
                      base_url=base_url, no_reasoning_content=no_reasoning_content)
    else:
        return True, f"Error: Unsupported AI_VENDOR '{vendor}'. Use 'openai', 'xai', or 'gemini'.", None
    
    if result['error']:
        return True, result['error_message'], None
    else:
        full_response = ''.join(result['text']).strip(' ,.;:')
        content_marker = "\n\n########################## content ##########################\n\n"
        index = full_response.find(content_marker)
        if index != -1:
            main_content = full_response[index + len(content_marker):].strip(' ,.;:')
        else:
            main_content = full_response.strip(' ,.;:')
        return False, main_content, result['usage']  # Return usage object


if __name__ == '__main__':
    def stream_cb(chunk, is_reasoning):
        print(chunk, end='')

    conversation_history = [
        {"role": "user", "content": 'cached '*1200 + ', ' + "what's your model name"}
    ]

    error, response, usage = get_ai_response(conversation_history, stream_callback=stream_cb, no_reasoning_content=False)
    if error:
        print(f"\nError: {response}")
    else:
        print(f"\nFinal response: {response}")
        if usage:
            print(f"Usage - Prompt: {usage.prompt_tokens}, Completion: {usage.completion_tokens}, "
                  f"Reasoning: {usage.reasoning_tokens}, Cached: {usage.cached_tokens}")

    vendor = os.getenv('AI_VENDOR', 'openai').lower()
    model = os.getenv('AI_MODEL_NAME', 'gpt-3.5-turbo' if vendor == 'openai' else 'grok-beta' if vendor == 'xai' else 'models/gemini-2.5-flash')
    print(f"vendor: {vendor}, model: {model}")
