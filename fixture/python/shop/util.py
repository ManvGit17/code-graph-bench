import functools


def clamp(value):
    return max(value, 0)


def logged(fn):
    @functools.wraps(fn)
    def wrapper(*args):
        return fn(*args)

    return wrapper
