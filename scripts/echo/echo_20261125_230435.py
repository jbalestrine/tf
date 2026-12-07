import os
from typing import List
import json
import datetime  # Importing datetime here

def get_py_files(directory: str) -> List[str]:
    py_files = []
    for root, _, files in os.walk(directory):
        for file in files:
            if file.endswith(".py"):
                py_files.append(os.path.join(root, file))
    return py_files

def safe_json_loads(data: str) -> dict:
    try:
        return json.loads(data)
    except json.JSONDecodeError:
        return {"response": data}

def main():
    engine_path = "masterchief/ai/engine.py"
    current_date = str(datetime.date.today())  # Using datetime here
    scripts_folder = os.path.dirname(__file__)
    py_files = get_py_files(scripts_folder)
    num_py_files = len(py_files)

    engine_content = ""
    with open(engine_path, "r") as f:
        engine_content = f.read()

    # Change Agent Mode max_tokens from 1024 to 2048
    new_agent_mode = engine_content.replace("max_tokens=1024", "max_tokens=2048")

    # When json.loads() fails on a truncated tool response, extract and return the "response" text cleanly instead of raw JSON
    new_safe_json_loads = engine_content.replace("def safe_json_loads(data: str) -> Any:", f"def safe_json_loads(data: str) -> dict:\n    return {{\"response\": data}}")

    # Add a system message to print the current date and number of .py files in the scripts folder
    new_system_message = engine_content.replace("system: ", f"system: \n    - echo 'Current date: {current_date}' \n    - echo 'Number of .py files in the scripts folder: {num_py_files}' \n")

    with open(engine_path, "w") as f:
        f.write(new_agent_mode)
        f.write("\n\n")
        f.write(new_safe_json_loads)
        f.write("\n\n")
        f.write(new_system_message)

    print("Script executed successfully.")

if __name__ == "__main__":
    main()
