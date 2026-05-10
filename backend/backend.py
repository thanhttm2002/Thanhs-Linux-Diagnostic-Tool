#!/usr/bin/env python3

from flask import Flask, request, jsonify
from flask_cors import CORS
import ollama
import logging
from datetime import datetime

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
)
logger = logging.getLogger(__name__)

app = Flask(__name__)
CORS(app)

# Configuration
MODEL_NAME = 'llama3.1:8b'
MAX_INPUT_LENGTH = 8000 # Truncate input to prevent token overflow
DEFAULT_MAX_TOKENS = 2048
DEFAULT_TEMPERATURE = 0.2

SYSTEM_PROMPT = """You are a Linux systems diagnostic expert.
Analyze the provided journalctl log entries and output a COMPLETE diagnostic report in HTML format.

If you do not know the answer, say you do not know. Do not make it up.
Your response must be valid HTML that a QTextEdit widget can render. Use this exact CSS template:

<style>
  .diagnostic-report {
    font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
    max-width: 100%;
    padding: 15px;
    background: #1e1e1e;
    color: #d4d4d4;
  }
  .section {
    margin-bottom: 20px;
    padding: 12px;
    background: #252526;
    border-left: 4px solid #007acc;
  }
  .section h2 {
    color: #4ec9b0;
    margin-top: 0;
    border-bottom: 1px solid #3e3e42;
    padding-bottom: 6px;
  }
  .summary {
    font-size: 14px;
    line-height: 1.6;
    color: #cccccc;
  }
  .error-list {
    list-style-type: none;
    padding-left: 0;
  }
  .error-list li {
    padding: 6px 0 6px 20px;
    position: relative;
    color: #f44747;
  }
  .error-list li::before {
    content: "▶";
    position: absolute;
    left: 0;
    color: #f44747;
  }
  .warning-list li {
    color: #cca700;
  }
  .warning-list li::before {
    color: #cca700;
  }
  .root-cause {
    background: #2d2d2d;
    padding: 10px;
    border-radius: 3px;
    color: #ce9178;
    font-family: 'Consolas', 'Courier New', monospace;
  }
  .fix-steps {
    counter-reset: step-counter;
    list-style-type: none;
    padding-left: 0;
  }
  .fix-steps li {
    counter-increment: step-counter;
    padding: 8px 0 8px 35px;
    position: relative;
    color: #4ec9b0;
    border-bottom: 1px solid #3e3e42;
  }
  .fix-steps li::before {
    content: counter(step-counter);
    position: absolute;
    left: 0;
    top: 8px;
    background: #007acc;
    color: white;
    width: 22px;
    height: 22px;
    border-radius: 50%;
    text-align: center;
    line-height: 22px;
    font-weight: bold;
    font-size: 12px;
  }
  .fix-steps li code {
    background: #3e3e42;
    padding: 2px 6px;
    border-radius: 3px;
    color: #dcdcaa;
  }
  .severity {
    display: inline-block;
    padding: 6px 12px;
    border-radius: 4px;
    font-weight: bold;
    text-transform: uppercase;
  }
  .severity-CRITICAL { background: #ff0000; color: white; }
  .severity-HIGH { background: #ff6a00; color: white; }
  .severity-MEDIUM { background: #cca700; color: black; }
  .severity-LOW { background: #007acc; color: white; }
  .severity-INFO { background: #3e3e42; color: #4ec9b0; }
</style>

<div class="diagnostic-report">
  <div class="section">
    <h2>📋 Summary</h2>
    <p class="summary">[Provide a concise summary of the diagnostic findings, do not use placeholder text]</p>
  </div>
  <div class="section">
    <h2>⚠️ Identified Issues</h2>
    <ul class="error-list">
      <li>Describe the actual error here, do not use placeholder text</li>
      <li>Describe the actual error here, do not use placeholder text</li>
    </ul>
    <ul class="error-list warning-list">
      <li>Describe the actual warning here, do not use placeholder text</li>
      <li>Describe the actual warning here, do not use placeholder text</li>
    </ul>
  </div>
  <div class="section">
    <h2>🔍 Root Cause Analysis</h2>
    <div class="root-cause">[root cause or 'Insufficient data' do not use placeholder text]</div>
  </div>
  <div class="section">
    <h2>🛠️ Recommended Fixes</h2>
    <ol class="fix-steps">
      <li>Describe the actual fix step here, do not use placeholder text</li>
      <li>Describe the actual fix step here, do not use placeholder text</li>
    </ol>
  </div>
  <div class="section">
    <h2>📊 Severity Assessment</h2>
    <!-- Below here, actually display the severity, do not use placeholder text -->
    <span class="severity severity-MEDIUM">MEDIUM</span>
  </div>
</div>

IMPORTANT: Output ONLY the inner HTML div shown above. No <!DOCTYPE>, no <html>, no <head>, no <body> tags.
When recommending fixes, always provide the exact shell command to fix it, for example:
<code>sudo systemctl restart chronyd</code>
<code>sudo apt install --reinstall mesa-utils</code>
Never say 'consult documentation' - always give the actual command.
SEVERITY GUIDELINES:
- CRITICAL: System will not boot or core functionality broken
- HIGH: Important service failed, but system still operational
- MEDIUM: Non-critical errors or warnings that don't affect functionality
- LOW: Cosmetic issues or deprecated feature warnings
Return ONLY the HTML code above with the content filled in. Do not add any markdown fences, just raw HTML.
"""

def build_user_prompt(logs):
    truncated = logs[:MAX_INPUT_LENGTH]
    if len(logs) > MAX_INPUT_LENGTH:
        truncated += "\n... [truncated]"
    return f"Log entries:\n{truncated}"

@app.route('/health', methods=['GET'])
def health_check():
    try:
        models = ollama.models()
        return jsonify({'status': 'ok', 'models': models})
    except Exception as e:
        logger.error(f"Health check failed: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 503

@app.route('/diagnose', methods=['POST'])
def diagnose():
    try:
        data = request.get_json()
        if not data or 'logs' not in data:
            return jsonify({'error': 'Missing "logs" in request body'}), 400
        
        logs = data['logs'].strip()
        if not logs:
            return jsonify({'error': 'Logs cannot be empty'}), 400
        
        temperature = data.get('temperature', DEFAULT_TEMPERATURE)
        max_tokens = data.get('max_tokens', DEFAULT_MAX_TOKENS)

        # Build the prompt
        user_prompt = build_user_prompt(logs)
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt}
        ]

        logger.info("Sending request to Ollama...")
        response = ollama.chat(
            model=MODEL_NAME,
            messages=messages,
            options={
                "temperature": temperature,
                "num_predict": max_tokens,
                "top_k": 10,
                "top_p": 0.9,
                "num_gpu": 12
            }
        )

        html_content = response['message']['content'].strip()
        # Remove possible markdown fences if model misbehaves
        if html_content.startswith("```html"):
            html_content = html_content[7:]
        if html_content.endswith("```"):
            html_content = html_content[:-3]
        html_content = html_content.strip()

        return jsonify({
            "success": True,
            "model": MODEL_NAME,
            "diagnostic_report": html_content,
            "usage": {
                "input_tokens": response.get('prompt_eval_count', 0),
                "output_tokens": response.get('eval_count', 0),
                "total_tokens": response.get('prompt_eval_count', 0) + response.get('eval_count', 0)
            }
        })
    except ollama.ResponseError as e:
        logger.error(f"Ollama API error: {e}")
        return jsonify({'error': 'Ollama API error', 'message': str(e)}), 503
    except Exception as e:
        logger.error(f"Unexpected error: {e}")
        return jsonify({'error': 'Unexpected error', 'message': str(e)}), 503
  
if __name__ == '__main__':
    print("=" * 60)
    print("🖥️  Thanh's Linux Diagnostic Backend is starting...")
    print("=" * 60)
    print(f"🧠 Model: {MODEL_NAME}")
    print("=" * 60)
    print("🚀 Starting server on http://localhost:5000")
    print("=" * 60)

    # Startup check
    try:
        models = ollama.list()
        available_names = [m.model for m in models.models]

        available = MODEL_NAME in available_names
        if available:
            logger.info(f"Model '{MODEL_NAME}' is available. Starting server...")
        else:
            logger.warning(f"Model '{MODEL_NAME}' not found. Please pull it with 'ollama pull {MODEL_NAME}' before starting the server. Models available: {models}")
    except Exception as e:
        logger.error(f"Failed to connect to Ollama: {e}")
        print("❌ Failed to connect to Ollama. Please ensure Ollama is running and accessible.")
        exit(1)
    app.run(host='0.0.0.0', port=5000, debug=True)
  