# vim: sw=4 sts=4 et fileencoding=utf8 nomod
# Copyright 2026 Andrew Bettison

"""Settings for ACS clients.
"""

import logging
from pathlib import Path
import pydantic
import tomllib

class Mailerlite(pydantic.BaseModel):
    api_key: str
    page_size: int  = 1000 # maximum allowed by Mailerlite API

class Settings(pydantic.BaseModel):
    dry_run: bool = False
    mailerlite: Mailerlite

def load() -> Settings:
    filename = 'acs-settings.toml'
    path = find_file(filename)
    if path is None:
        raise NotFound(f'not found: {filename}')
    try:
        with path.open("rb") as f:
            raw_data = tomllib.load(f)
        return Settings.model_validate(raw_data, strict=True, extra='forbid')
    except OSError as e:
        raise CannotRead(f'cannot read {path}: {e.strerror}')
    except tomllib.TOMLDecodeError as e:
        raise SyntaxError(f"TOML syntax error in {path}:\n  - {e}") from e
    except pydantic.ValidationError as e:
        details = _format_validation_error(e)
        raise ValidationError(f"invalid settings in {path}:\n{details}") from e

class Error(Exception):
    pass

class NotFound(Error):
    pass

class CannotRead(Error):
    pass

class SyntaxError(Error):
    pass

class ValidationError(Error):
    pass

def find_file(name: str) -> Path | None:
    directory = Path('.')
    while True:
        resolved = directory.resolve()
        if resolved.parent == resolved: break
        path = directory / name
        if path.is_file(): return path
        directory = directory / '..'
    return None

def _format_validation_error(err: ValidationError) -> str:
    lines = []
    for e in err.errors():
        loc = ".".join(str(part) for part in e["loc"]) or "root"
        lines.append(f"  - {loc}: {e['msg']}")
    return "\n".join(lines)
