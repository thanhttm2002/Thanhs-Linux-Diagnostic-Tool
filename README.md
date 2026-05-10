# Thanh's Linux Diagnostic Tool

A desktop app that fetches and analyzes `journalctl` system logs using a local AI model. Filter logs by unit type and time range, then let the LLM identify errors, root causes, and exact shell commands to fix them.

---

## Requirements

- Python 3.10+
- [Ollama](https://ollama.com) installed and running
- `llama3.1:8b` model pulled

```bash
# You can use other models for this
ollama pull llama3.1:8b
```

## Setup & Usage

Install dependencies, start the backend Flask API server, then start the GUI frontend app:

```bash
pip install -r backend/requirements.txt
pip install -r frontend/requirements.txt
```

## Project Structure

```
├── backend/
   ├── backend.py          # Flask API server, talks to Ollama
   └── requirements.txt
├── frontend/
   ├── diagnostic_tool.py  # PyQt6 GUI
   └── requirements.txt
```
## How It Works

1. Select a **unit type** and **time range** in the GUI
2. Click **Fetch Logs** to pull entries from `journalctl`
3. Click **Diagnose with AI** to send logs to the local LLM
4. A structured report appears with identified issues, root cause analysis, severity, and fix commands

## Screenshot
<img width="1006" height="597" alt="The GUI frontend for the app" src="https://github.com/user-attachments/assets/3afa47d4-f7b6-4523-82ca-2861be7d2823" />
