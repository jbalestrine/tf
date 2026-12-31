#!/data/data/com.termux/files/usr/bin/bash
set -e

GH_HOST="github.com"
REPO_URL="https://${GH_HOST}/jbalestrine/tf.git"

HF_HOST="huggingface.co"
MODEL_URL="https://${HF_HOST}/unsloth/Qwen3-1.7B-GGUF/resolve/main/Qwen3-1.7B-Q4_K_M.gguf"

echo "=== 1. Updating Termux & Installing Build Tools ==="
pkg update -y && pkg upgrade -y
pkg install -y python python-pip python-psutil python-numpy git clang cmake ninja make libopenblas curl

echo "=== 2. Cloning MasterChief (android branch) ==="
mkdir -p ~/git_test
cd ~/git_test
if [ ! -d "tf/.git" ]; then
    git clone -b android "$REPO_URL"
fi
cd ~/git_test/tf

echo "=== 3. Installing Requirements & ARM-Optimized llama-cpp-python ==="
[ -f requirements.txt ] && [ -f requirements.txt ] && pip install -r requirements.txt || true || true
if ! python -c "import llama_cpp" 2>/dev/null; then
    CMAKE_ARGS="-DGGML_NATIVE=ON -DGGML_OPENMP=OFF" pip install --no-cache-dir llama-cpp-python
    CTYPES_FILE=$(python -c "import os, sysconfig; print(os.path.join(sysconfig.get_paths()['purelib'], 'llama_cpp', '_ctypes_extensions.py'))")
    sed -i 's/sys.platform.startswith("linux")/sys.platform.startswith("linux") or "android" in sys.platform/' "$CTYPES_FILE"
else
    echo "llama-cpp-python already installed and working, skipping build."
fi

echo "=== 5. Downloading Qwen3-1.7B-Q4_K_M.gguf (~1.1 GB) ==="
mkdir -p ~/git_test/tf/models
if [ ! -f ~/git_test/tf/models/Qwen3-1.7B-Q4_K_M.gguf ]; then
    curl -L --progress-bar -o ~/git_test/tf/models/Qwen3-1.7B-Q4_K_M.gguf "$MODEL_URL"
fi

echo "=== 6. Creating One-Tap Home Screen Launcher ==="
mkdir -p ~/.shortcuts
cat << 'LAUNCH' > ~/.shortcuts/MasterChief.sh
#!/data/data/com.termux/files/usr/bin/bash
termux-wake-lock
export ECHO_LLM_WORKER_PYTHON=/data/data/com.termux/files/usr/bin/python
if ! pgrep -f "python.*main.py" > /dev/null; then
    cd ~/git_test/tf
    nohup python main.py --host 127.0.0.1 --port 8080 > ~/masterchief.log 2>&1 &
    sleep 2
fi
termux-open-url http://127.0.0.1:8080
LAUNCH
chmod +x ~/.shortcuts/MasterChief.sh

echo "=== 7. Configuring Environment & Starting Server ==="
grep -qxF 'export ECHO_LLM_WORKER_PYTHON=/data/data/com.termux/files/usr/bin/python' ~/.bashrc || \
    echo 'export ECHO_LLM_WORKER_PYTHON=/data/data/com.termux/files/usr/bin/python' >> ~/.bashrc
export ECHO_LLM_WORKER_PYTHON=/data/data/com.termux/files/usr/bin/python

termux-wake-lock
python main.py --host 127.0.0.1 --port 8080
