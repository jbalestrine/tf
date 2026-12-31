"""addon.py — MasterChief Blueprint for LinksAddon"""
from flask import Blueprint, jsonify, request, render_template_string, session, abort
from pathlib import Path
from functools import wraps

bp = Blueprint('LinksAddon', __name__, url_prefix='/modules/LinksAddon')

def require_role(*roles):
    """Decorator: require the current user to have one of the given roles."""
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            from flask import session, abort
            user_role = session.get('role', 'guest')
            if user_role not in roles:
                abort(403)
            return f(*args, **kwargs)
        return wrapper
    return decorator

@bp.route('/')
def index():
    return render_template_string(open(Path(__file__).parent / 'templates' / 'index.html').read())


def init(app):
    """Called by MasterChief to register this module."""
    app.register_blueprint(bp)
    print(f'Module LinksAddon registered at /modules/LinksAddon')

```python
from addon import Addon

class MasterMenuEditorAddon(Addon):
    def __init__(self):
        super().__init__()

    def edit_menu(self):
        # Read the current content of the master_menu.html file
        with open('templates/master_menu.html', 'r') as file:
            content = file.read()

        # Allow the user to input new menu items or modify existing ones
        # This is a simplified example; you'll need to implement the actual logic
        new_content = content.replace('<!-- Existing Menu Item -->', '<a href="new_url">New Menu Item</a>')

        # Write the updated content back to the master_menu.html file
        with open('templates/master_menu.html', 'w') as file:
            file.write(new_content)

        return "Menu updated successfully!"
```