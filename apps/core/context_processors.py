from django.conf import settings


def app_version_context(request):
    """Exposes Filvora's single-source-of-truth version strings to every template."""
    return {
        'APP_VERSION': settings.APP_VERSION,
        'APP_VERSION_SHORT': settings.APP_VERSION_SHORT,
        'APP_VERSION_FULL': settings.APP_VERSION_FULL,
        'APP_RELEASE_TAG': settings.APP_RELEASE_TAG,
    }
