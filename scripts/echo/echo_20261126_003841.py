# Importing the new get_config_files function
from pathlib import Path
import os
def get_config_files(directory='.'):
    config_files = []
    for foldername, subfolders, filenames in os.walk(directory):
        for filename in [f for f in filenames if f.endswith(('.py', '.json'))]:
            config_files.append(filename)
    return config_files

# Modified route for page editor save
@app.route('/api/page-editor/backups', methods=['POST'])
def save_page():
    # Add the configuration files to the 'd' data structure
    d = request.get_json(silent=True) or {}
    config_files = get_config_files()
    d['config_files'] = config_files

    if d.get('confirm') is not True:
        return jsonify({'ok': False, 'error': 'Confirm the save first.'}), 400

    def work():
        result = _page_editor().save(d.get('path'), d.get('start'), d.get('end'), d.get('text'), d.get('sha'))
        _echo_operator_audit('page_editor_save', path=d.get('path'), backup=result['backup'])
        return result

    return _page_editor_call(work)
