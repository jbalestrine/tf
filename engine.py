import os

def get_config_files(directory='.'):
    config_files = []
    for foldername, subfolders, filenames in os.walk(directory):
        for filename in [f for f in filenames if f.endswith(('.py', '.json'))]:
            config_files.append(filename)
    return config_files

def add_config_list_to_source(source_code, config_files):
    source_code += """\n# List of configuration files
CONFIGURATION_FILES = [\n"""
    for file in config_files:
        source_code += f"    '{file}',\n"
    source_code += "]\n\n"
    return source_code

def main():
    config_files = get_config_files()
    source_code = ""  # Get the existing source code of the echo-chat01 page
    source_code = add_config_list_to_source(source_code, config_files)

    with open('echo-chat01.py', 'w') as file:
        file.write(source_code)

if __name__ == "__main__":
    main()
