import os
import base64
from typing import Dict, Any
from modules.utils import validate_file_path

TOOL_SCHEMA = {
    "type": "function",
    "function": {
        "name": "view_image",
        "description": (
            "Attach an image so you (the model) can actually SEE it — use this to read a captcha, "
            "inspect a screenshot, or look at a chart/diagram. The image is added to the conversation "
            "as a follow-up message you can view on your next turn; the tool result itself only reports "
            "status/metadata, not the pixels. "
            "`file_path` may be a local image file (png/jpg/jpeg/gif/webp/bmp), an http(s):// URL, or a "
            "data: URL. Local files are read relative to `workdir` (or an absolute path) and must be under "
            "10MB. Typical captcha flow: capture/download the image to a file via the shell tool (e.g. a "
            "screenshot or curl), then call view_image on that file, then answer based on what you see. "
            "Requires a vision-capable model (AI_MODEL_NAME); a text-only model will reject the image."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "file_path": {
                    "type": "string",
                    "description": "Local image path (relative to workdir or absolute), or an http(s):// / data: URL."
                },
                "workdir": {"type": "string"},
                "detail": {
                    "type": "string",
                    "enum": ["low", "high", "auto"],
                    "description": "Optional vision detail hint. Use 'high' for small/dense images like captchas. Omit to use the provider default."
                }
            },
            "required": ["file_path", "workdir"]
        }
    }
}

_MAX_BYTES = 10 * 1024 * 1024  # 10 MB

_EXT_TO_MEDIA = {
    '.png': 'image/png',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.gif': 'image/gif',
    '.webp': 'image/webp',
    '.bmp': 'image/bmp',
}


def _sniff_media_type(data: bytes) -> str:
    """Best-effort image media type from magic bytes (fallback when the file
    extension is unknown/misleading)."""
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if data.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if data.startswith(b'GIF87a') or data.startswith(b'GIF89a'):
        return 'image/gif'
    if data.startswith(b'RIFF') and data[8:12] == b'WEBP':
        return 'image/webp'
    if data.startswith(b'BM'):
        return 'image/bmp'
    return 'image/png'


def execute(args: Dict[str, Any], context: Dict[str, Any]) -> Dict[str, Any]:
    """Encode an image into an OpenAI image_url content part and signal the
    handler (via the reserved `__image_parts__` key) to inject it as a user
    message the model can view next turn."""
    logger = context.get('logger')
    workdir = args.get('workdir', '.')
    file_path = args.get('file_path') or args.get('path')
    detail = args.get('detail')

    if not file_path:
        return {'status': 'error', 'message': 'file_path is required'}

    try:
        if file_path.startswith(('http://', 'https://', 'data:')):
            # Pass remote/data URLs straight through — the provider fetches them.
            url = file_path
            media_type = None
            size_bytes = None
        else:
            try:
                if not validate_file_path(file_path, workdir):
                    return {'status': 'error', 'message': f'Invalid path: {file_path}'}
            except Exception as e:
                return {'status': 'error', 'message': f'Invalid path: {file_path}: {str(e)}'}

            full_path = file_path if os.path.isabs(file_path) else os.path.join(workdir, file_path)
            if not os.path.exists(full_path):
                return {'status': 'error', 'message': f'File does not exist: {full_path}'}

            size_bytes = os.path.getsize(full_path)
            if size_bytes > _MAX_BYTES:
                return {
                    'status': 'error',
                    'message': f'Image too large ({size_bytes} bytes); limit is {_MAX_BYTES} bytes.'
                }

            with open(full_path, 'rb') as f:
                data = f.read()
            ext = os.path.splitext(full_path)[1].lower()
            media_type = _EXT_TO_MEDIA.get(ext) or _sniff_media_type(data)
            b64 = base64.b64encode(data).decode('ascii')
            url = f'data:{media_type};base64,{b64}'

        image_url: Dict[str, Any] = {'url': url}
        if detail in ('low', 'high', 'auto'):
            image_url['detail'] = detail

        return {
            'status': 'success',
            'file_path': file_path,
            'media_type': media_type,
            'size_bytes': size_bytes,
            'message': 'Image attached as a follow-up user message; view it on your next turn.',
            '__image_parts__': [{'type': 'image_url', 'image_url': image_url}],
        }
    except Exception as e:
        if logger:
            logger.error(f'view_image failed for {file_path}: {str(e)}')
        return {'status': 'error', 'message': str(e)}
