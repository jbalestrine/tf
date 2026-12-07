import os

def get_config_files(directory='.'):
    files = []
    for foldername, subfolders, filenames in os.walk(directory):
        for filename in [f for f in filenames if f.endswith('.cfg')]:
            files.append(os.path.join(foldername, filename))
    return files

config_files = get_config_files()
print("The following configuration files can be found:\n")
for file in config_files:
    print(f"{file}")
