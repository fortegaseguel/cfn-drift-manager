"""Global local settings. Only the template directory is stored."""
import os
import tempfile
from pathlib import Path
import yaml

from .local_source import root_path


def config_path():
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home()/".config").expanduser()
    return base/"cfn-drift-manager"/"settings.yaml"


def load_directory(path):
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        value = data.get("templates_dir") if isinstance(data,dict) else None
        return str(root_path(value)) if value else None
    except (OSError,ValueError,TypeError,yaml.YAMLError):
        return None
    except Exception:
        # Missing or invalid saved directory must not prevent startup.
        return None


def save_directory(path, root):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True,mode=0o700)
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,delete=False) as stream:
        name = stream.name
        yaml.safe_dump({"templates_dir":str(root) if root else None},stream,sort_keys=False,allow_unicode=True)
    try:
        os.chmod(name,0o600)
        os.replace(name,path)
    finally:
        if os.path.exists(name):
            os.unlink(name)
