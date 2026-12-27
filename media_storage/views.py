import mimetypes

from django.core.files.storage import default_storage
from django.http import FileResponse, Http404
from django.views.decorators.http import require_safe

INLINE_TYPES = {'image/jpeg', 'image/png', 'image/webp', 'image/gif'}


@require_safe
def serve_media(request, name):
    """Sajikan unggahan. Tanpa login, karena aplikasi mobile memuat foto tanpa cookie."""
    try:
        content = default_storage.open(name)
    except OSError:
        raise Http404('Berkas tidak ditemukan.')
    content_type = mimetypes.guess_type(name)[0]
    inline = content_type in INLINE_TYPES
    response = FileResponse(
        content,
        as_attachment=not inline,
        content_type=content_type if inline else 'application/octet-stream',
    )
    response['X-Content-Type-Options'] = 'nosniff'
    response['Cache-Control'] = 'private, max-age=86400'
    return response
