from django.conf import settings


def absolute_media_url(request, url):
    """URL absolut untuk aplikasi mobile.

    Proxy PWS meneruskan permintaan sebagai HTTP, jadi Django mengira situsnya HTTP.
    Aplikasi mobile menolak foto yang skemanya beda dari alamat server (HTTPS).
    """
    absolute = request.build_absolute_uri(url)
    if settings.IS_DEPLOYMENT and absolute.startswith('http://'):
        return 'https://' + absolute[len('http://'):]
    return absolute
