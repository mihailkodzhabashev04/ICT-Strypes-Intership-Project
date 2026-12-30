from rest_framework.views import exception_handler


def describe_errors(errors):
    if isinstance(errors, dict):
        return '; '.join(
            f'{field}: {describe_errors(messages)}'
            for field, messages in errors.items()
        )
    if isinstance(errors, list):
        return '; '.join(describe_errors(message) for message in errors)
    return str(errors)


def api_exception_handler(exc, context):
    response = exception_handler(exc, context)
    if response is None:
        return None

    codes = {
        400: 'INVALID_INPUT',
        401: 'AUTHENTICATION_REQUIRED',
        403: 'FORBIDDEN',
        404: 'NOT_FOUND',
        405: 'METHOD_NOT_ALLOWED',
        406: 'NOT_ACCEPTABLE',
        415: 'UNSUPPORTED_MEDIA_TYPE',
        429: 'THROTTLED',
    }
    errors = response.data
    if isinstance(errors, dict) and set(errors) == {'detail'}:
        errors = errors['detail']
    response.data = {
        'code': codes.get(response.status_code, 'ERROR'),
        'detail': describe_errors(errors),
    }
    return response
