#!/data/data/com.termux/files/usr/bin/bash
termux-wake-unlock
if pgrep -f "python.*main.py" > /dev/null; then
    pkill -f "python.*main.py"
fi