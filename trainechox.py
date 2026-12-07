import os
import json

TARGET_DIR = "."
OUTPUT_FILE = "iac_train.jsonl"
EXTENSIONS = (".ps1", ".tf")
IGNORE_DIRS = {".git", ".terraform", "__pycache__", "venv", ".venv", "node_modules", "data", "models"}

def build_prompt(filename, ext, code):
    lines = [line.strip().lstrip("#/").strip() for line in code.splitlines()[:5] if line.strip().startswith(("#", "//"))]
    desc = " ".join(lines) if lines else filename
    lang = {".py": "Python", ".ps1": "PowerShell", ".tf": "Terraform"}.get(ext, "IaC")
    return f"Write a {lang} script for {desc} following our infrastructure standards."

count = 0
with open(OUTPUT_FILE, "w", encoding="utf-8") as out:
    for root, dirs, files in os.walk(TARGET_DIR):
        dirs[:] = [d for d in dirs if d not in IGNORE_DIRS]
        for file in files:
            if file == "export_iac.py":
                continue
            ext = os.path.splitext(file)[1].lower()
            if ext in EXTENSIONS:
                path = os.path.join(root, file)
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        code = f.read().strip()
                    if not code:
                        continue
                    # Uses Echo Training Studio's exact required schema
                    row = {
                        "prompt": build_prompt(file, ext, code),
                        "completion": code
                    }
                    out.write(json.dumps(row) + "\n")
                    count += 1
                except Exception as e:
                    print(f"Skipped {path}: {e}")

print(f"Done! Created {OUTPUT_FILE} with {count} scripts.")
