#!/usr/bin/env python3

import sys
import subprocess
from datetime import datetime, timedelta
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QComboBox, QDateTimeEdit, QTextEdit, QLabel,
    QCheckBox, QGroupBox, QGridLayout, QMessageBox, QSplitter,
    QDialog, QDialogButtonBox, QLineEdit, QFormLayout
)
from PyQt6.QtCore import Qt, QDateTime, QThread, pyqtSignal, QTimer, QSettings
from PyQt6.QtGui import QFont, QTextCursor, QAction
import requests
import re

class SettingsDialog(QDialog):
    def __init__(self, current_url, parent=None):
        super().__init__(parent)
        self.setWindowTitle("API Settings")
        self.setModal(True)
        
        layout = QFormLayout()
        
        # API URL input
        self.url_input = QLineEdit(current_url)
        self.url_input.setPlaceholderText("http://192.168.110.64:5000")
        layout.addRow("Backend API URL:", self.url_input)
        
        # Timeout settings
        self.timeout_input = QLineEdit("240")
        self.timeout_input.setPlaceholderText("240")
        layout.addRow("Request Timeout (seconds):", self.timeout_input)
        
        # Buttons
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | 
            QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)
        
        self.setLayout(layout)
    
    def get_url(self):
        return self.url_input.text().strip()
    
    def get_timeout(self):
        try:
            return int(self.timeout_input.text().strip())
        except ValueError:
            return 240

class LogFetchWorker(QThread):
    finished = pyqtSignal(str, str) # stdout, stderr
    error = pyqtSignal(str) # error message

    def __init__(self, command):
        super().__init__()
        self.command = command
    
    def run(self):
        try:
            result = subprocess.run(
                self.command,
                shell=True,
                capture_output=True,
                text=True,
                timeout=30
            )
            self.finished.emit(result.stdout, result.stderr)
        except subprocess.TimeoutExpired:
            self.error.emit("Command timed out")
        except Exception as e:
            self.error.emit(str(e))

class DiagnosisWorker(QThread):
    finished = pyqtSignal(object) # diagnostic results
    error = pyqtSignal(str) # error message

    def __init__(self, logs, backend_url, timeout=240):
        super().__init__()
        self.logs = logs
        self.backend_url = backend_url
        self.timeout = timeout
    
    def run(self):
        try:
            response = requests.post(
                f"{self.backend_url}/diagnose",
                json={
                    "logs": self.logs,
                    "temperature": 0.2,
                    "max_tokens": 2048
                },
                timeout=self.timeout
            )

            if response.status_code == 200:
                data = response.json()
                if data.get("success"):
                    self.finished.emit(data)
                else:
                    self.error.emit(f"Backend error: {data.get('error', 'Unknown backend error')}")
            else:
                self.error.emit(f"Backend error: HTTP {response.status_code}")
        
        except requests.exceptions.ConnectionError as e:
            self.error.emit(
                "Cannot connect to AI backend.\n\n"
                "Make sure the Flask server is running:\n"
            )
        except requests.exceptions.Timeout:
            self.error.emit("AI diagnosis timed out")
        except Exception as e:
            self.error.emit(str(e))

class DiagnosticViewer(QMainWindow):
    def __init__(self):
        super().__init__()
        self.current_command = ""
        
        # Load settings
        self.settings = QSettings("LinuxDiagnostic", "DiagnosticViewer")
        self.api_url = self.settings.value("api_url", "http://192.168.110.64:5000")
        self.api_timeout = int(self.settings.value("api_timeout", "240"))
        
        self.init_ui()
        self.create_menu_bar()
    
    def create_menu_bar(self):
        menubar = self.menuBar()
        
        # Settings menu
        settings_menu = menubar.addMenu("Settings")
        
        # API Settings action
        api_settings_action = QAction("API Configuration", self)
        api_settings_action.triggered.connect(self.open_settings_dialog)
        settings_menu.addAction(api_settings_action)
        
        # View current settings action
        view_settings_action = QAction("View Current Settings", self)
        view_settings_action.triggered.connect(self.view_current_settings)
        settings_menu.addAction(view_settings_action)
        
        # Help menu
        help_menu = menubar.addMenu("Help")
        
        # About action
        about_action = QAction("About", self)
        about_action.triggered.connect(self.show_about)
        help_menu.addAction(about_action)
    
    def create_filter_section(self):
        filter_group = QGroupBox("Filter Logs")
        filter_layout = QGridLayout()

        # Unit type filter
        filter_layout.addWidget(QLabel("Unit Type:"), 0, 0)
        self.unit_combo = QComboBox()
        self.unit_combo.addItems([
            "All Units",
            "Service Units (--unit=*.service)",
            "NetworkManager + networkd",
            "SSH Service",
            "Systemd Units",
            "Kernel Messages",
            "Boot Messages"
        ])
        filter_layout.addWidget(self.unit_combo, 0, 1)
        # Time range filter
        filter_layout.addWidget(QLabel("Time Range:"), 1, 0)
        self.time_preset_combo = QComboBox()
        self.time_preset_combo.addItems([
            "Last 1 hour",
            "Last 6 hours",
            "Last 12 hours",
            "Last 24 hours",
            "Last 7 days",
            "Today",
            "Yesterday"
        ])
        filter_layout.addWidget(self.time_preset_combo, 1, 1)

        filter_group.setLayout(filter_layout)
        return filter_group
    
    def build_journalctl_command(self):
        command = "journalctl -xe"

        # Add unit filter
        unit_index = self.unit_combo.currentIndex()
        if unit_index == 1:
            command += " --unit=*.service"
        elif unit_index == 2:
            command += " --unit=NetworkManager.service --unit=systemd-networkd.service"
        elif unit_index == 3:
            command += " --unit=sshd.service"
        elif unit_index == 4:
            command += " --unit=systemd-logind.service --unit=systemd-resolved.service --unit=systemd-networkd.service"
        elif unit_index == 5:
            command += " -k"
        elif unit_index == 6:
            command += " -b"

        # Add time filter
        time_index = self.time_preset_combo.currentIndex()
        now = datetime.now()
        if time_index == 0: # Last 1 hour
            since_time = now - timedelta(hours=1)
            command += f" --since='{since_time.strftime('%Y-%m-%d %H:%M:%S')}'"
        elif time_index == 1: # Last 6 hours
            since_time = now - timedelta(hours=6)
            command += f" --since='{since_time.strftime('%Y-%m-%d %H:%M:%S')}'"
        elif time_index == 2: # Last 12 hours
            since_time = now - timedelta(hours=12)
            command += f" --since='{since_time.strftime('%Y-%m-%d %H:%M:%S')}'"
        elif time_index == 3: # Last 24 hours
            since_time = now - timedelta(days=1)
            command += f" --since='{since_time.strftime('%Y-%m-%d %H:%M:%S')}'"
        elif time_index == 4: # Last 7 days
            since_time = now - timedelta(days=7)
            command += f" --since='{since_time.strftime('%Y-%m-%d %H:%M:%S')}'"
        elif time_index == 5: # Today
            today_start = datetime(now.year, now.month, now.day)
            command += f" --since='{today_start.strftime('%Y-%m-%d %H:%M:%S')}'"
        elif time_index == 6: # Yesterday
            yesterday_start = datetime(now.year, now.month, now.day) - timedelta(days=1)
            yesterday_end = yesterday_start + timedelta(days= 1)
            command += f" --since='{yesterday_start.strftime('%Y-%m-%d %H:%M:%S')}' --until='{yesterday_end.strftime('%Y-%m-%d %H:%M:%S')}'"
        command += " --lines 1000"
        command += " -p err..warning"
        return command

    def fetch_logs(self):
        command = self.build_journalctl_command()
        self.current_command = command

        self.status_label.setText(f"Fetching logs...\nCommand: {command}")
        self.fetch_button.setEnabled(False)

        # Start worker thread to fetch logs
        self.worker = LogFetchWorker(command)
        self.worker.finished.connect(self.display_logs)
        self.worker.error.connect(self.handle_error)
        self.worker.start()
    
    def display_logs(self, stdout, stderr):
        self.fetch_button.setEnabled(True)

        if stderr:
            self.status_label.setText(f"Warning: {stderr[:200]}...")
        
        if stdout:
            self.log_display.setPlainText(stdout)
            self.status_label.setText(f"Logs fetched successfully. Displaying {len(stdout.splitlines())} lines.")
            cursor = self.log_display.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.Start)
        else:
            self.log_display.setPlainText("")
            self.status_label.setText("No logs found for the selected filters.")

    def diagnose_logs(self):
        logs = self.log_display.toPlainText()

        if not logs.strip():
            QMessageBox.warning(self, "No Data", "Please fetch logs before diagnosing.")
            return
        
        # Disable buttons while diagnosing
        self.fetch_button.setEnabled(False)
        self.diagnose_button.setEnabled(False)
        self.diagnose_button.setText("Analyzing...")
        self.clear_button.setEnabled(False)
        self.status_label.setText(f"🤖 Diagnosing logs with AI (API: {self.api_url})...")
        self.diagnostic_results_display.setHtml(
            "<div style='color: #4ec9b0; padding: 20px; text-align: center;'>"
            "<h3>🧠 AI Analysis in Progress...</h3>"
            "<p>AI is examining your logs. Please wait!</p>"
            f"<p style='font-size: 0.8em;'>Connecting to: {self.api_url}</p>"
            "</div>"
        )

        # Start worker thread to diagnose logs
        self.diagnosis_worker = DiagnosisWorker(logs, self.api_url, self.api_timeout)
        self.diagnosis_worker.finished.connect(self.display_diagnosis)
        self.diagnosis_worker.error.connect(self.handle_diagnosis_error)
        self.diagnosis_worker.start()

    def display_diagnosis(self, result):
        self.diagnose_button.setEnabled(True)
        self.diagnose_button.setText("Diagnose with AI")
        self.clear_button.setEnabled(True)
        self.fetch_button.setEnabled(True)

        html_content = result.get("diagnostic_report", "")

        # Extract just the body content if model returned a full HTML document
        if "<body>" in html_content:
            start = html_content.find("<body>") + len("<body>")
            end = html_content.find("</body>")
            html_content = html_content[start:end].strip()
        elif "<!DOCTYPE" in html_content or "<html" in html_content:
            # No body tags but still a full doc, strip head
            start = html_content.find("<body")
            if start == -1:
                # Just remove everything up to the first div
                start = html_content.find("<div")
            end = html_content.rfind(">") + 1
            html_content = html_content[start:end].strip()

        if html_content:
            self.diagnostic_results_display.setHtml(html_content)
            print(f"DEBUG html_content length: {len(html_content)}")
            print(f"DEBUG html_content preview: {html_content[:200]}")

            # Update status with usage info
            usage = result.get("usage", {})
            tokens_in = usage.get("input_tokens", "?")
            tokens_out = usage.get("output_tokens", "?")
            self.status_label.setText(f"AI diagnosis completed. Model used: {result.get('model', 'Unknown')}. Tokens used: {tokens_in} in, {tokens_out} out.")
        else:
            self.diagnostic_results_display.setHtml(
                "<div style='color: #f44747; padding: 20px; text-align: center;'>"
                "<h3>⚠️ No diagnostic report generated</h3>"
                "<p>The AI did not return a diagnostic report.</p>"
                "</div>"
            )
            self.status_label.setText("AI diagnosis completed but no report was generated.")

    def handle_diagnosis_error(self, error_message):
        self.diagnose_button.setEnabled(True)
        self.diagnose_button.setText("Diagnose with AI")
        self.clear_button.setEnabled(True)
        self.fetch_button.setEnabled(True)
        self.status_label.setText(f"Error during AI diagnosis: {error_message:100}")
        
        # Check for common errors and provide helpful messages
        if "Cannot connect" in error_message:
            detailed = (
                "<div style='color: #f44747; padding: 20px;'>"
                "<h3>🔌 Connection Error</h3>"
                f"<p>Cannot reach the AI backend server at <b>{self.api_url}</b></p>"
                "<p><b>Quick fix:</b></p>"
                "<ol style='color: #4ec9b0;'>"
                "<li>Check if the Flask server is running</li>"
                "<li>Verify the API URL in Settings → API Configuration</li>"
                "<li>Current URL: <code style='background:#3e3e42; padding:2px 6px; color:#dcdcaa;'>" + self.api_url + "</code></li>"
                "<li>Click Diagnose again</li>"
                "</ol>"
                "</div>"
            )
        elif "timed out" in error_message.lower():
            detailed = (
                "<div style='color: #cca700; padding: 20px;'>"
                "<h3>⏰ Analysis Timed Out</h3>"
                "<p>The AI took too long to analyze.</p>"
                "<p><b>Suggestions:</b></p>"
                "<ul style='color: #4ec9b0;'>"
                "<li>Use a shorter time range (Last 1 hour)</li>"
                "<li>Apply unit filters to reduce log volume</li>"
                "<li>Check if Ollama is running smoothly</li>"
                "<li>Increase timeout in Settings → API Configuration</li>"
                "</ul>"
                "</div>"
            )
        else:
            detailed = (
                f"<div style='color: #f44747; padding: 20px;'>"
                f"<h3>❌ Diagnosis Error</h3>"
                f"<p>{error_message}</p>"
                f"</div>"
            )
        self.diagnostic_results_display.setHtml(detailed)
    

    def handle_error(self, error_message):
        self.fetch_button.setEnabled(True)
        self.status_label.setText(f"Error fetching logs: {error_message}")
        QMessageBox.critical(self, "Error", f"Failed to fetch logs:\n{error_message}")

    def clear_logs(self):
        self.log_display.clear()
        self.diagnostic_results_display.clear()
        self.status_label.setText("Logs cleared. Ready to fetch new logs.")

    def open_settings_dialog(self):
        dialog = SettingsDialog(self.api_url, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            new_url = dialog.get_url()
            new_timeout = dialog.get_timeout()
            
            if new_url:
                self.api_url = new_url
                self.settings.setValue("api_url", new_url)
            
            self.api_timeout = new_timeout
            self.settings.setValue("api_timeout", str(new_timeout))
            
            self.status_label.setText(
                f"Settings updated! API URL: {self.api_url}, Timeout: {self.api_timeout}s"
            )
            
            QMessageBox.information(
                self, 
                "Settings Saved", 
                f"API Configuration updated:\n\n"
                f"URL: {self.api_url}\n"
                f"Timeout: {self.api_timeout} seconds\n\n"
                f"Changes will take effect on the next diagnosis."
            )
    
    def view_current_settings(self):
        QMessageBox.information(
            self,
            "Current Settings",
            f"<b>Backend API URL:</b> {self.api_url}<br>"
            f"<b>Request Timeout:</b> {self.api_timeout} seconds<br>"
            f"<b>Endpoint:</b> {self.api_url}/diagnose"
        )
    
    def show_about(self):
        QMessageBox.about(
            self,
            "About Linux Diagnostic Tool",
            "<h2>Linux Diagnostic Tool</h2>"
            "<p>Version 1.0</p>"
            "<p>A tool for analyzing system logs with AI assistance.</p>"
            "<p><b>Features:</b></p>"
            "<ul>"
            "<li>Fetch and filter journalctl logs</li>"
            "<li>AI-powered log analysis</li>"
            "<li>Customizable API endpoint</li>"
            "</ul>"
            "<p>Created by Thanh</p>"
        )

    def closeEvent(self, event):
        if hasattr(self, 'worker') and self.worker.isRunning():
            self.worker.terminate()
            self.worker.wait()
        super().closeEvent(event)

    def init_ui(self):
        self.setWindowTitle("Thanh's Linux Diagnostic Tool")
        self.setGeometry(100, 100, 800, 600)

        # Create central widget and layout
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)

        # Create filter section
        filter_section = self.create_filter_section()
        main_layout.addWidget(filter_section)

        # Create control layout
        control_layout = QHBoxLayout()

        # Create buttons
        self.fetch_button = QPushButton("Fetch logs")
        self.fetch_button.setStyleSheet("""
            QPushButton {
                background-color: #4CAF50;
                color: white;
                padding: 8px 16px;
                font-weight: bold;
                border-radius: 4px;
            }
            QPushButton:hover {
                background-color: #45a049;
            }
        """)
        self.fetch_button.clicked.connect(self.fetch_logs)

        self.clear_button = QPushButton("Clear")
        self.clear_button.clicked.connect(self.clear_logs)

        self.diagnose_button = QPushButton("Diagnose with AI")
        self.diagnose_button.clicked.connect(self.diagnose_logs)

        # API settings button
        self.settings_button = QPushButton("⚙ API Settings")
        self.settings_button.setToolTip(f"Current API: {self.api_url}")
        self.settings_button.clicked.connect(self.open_settings_dialog)
        self.settings_button.setStyleSheet("""
            QPushButton {
                background-color: #555;
                color: white;
                padding: 8px 16px;
                border-radius: 4px;
            }
            QPushButton:hover {
                background-color: #666;
            }
        """)

        control_layout.addWidget(self.fetch_button)
        control_layout.addWidget(self.clear_button)
        control_layout.addWidget(self.diagnose_button)
        control_layout.addWidget(self.settings_button)
        control_layout.addStretch()

        main_layout.addLayout(control_layout)

        # Create status label
        self.status_label = QLabel(f"Ready to fetch logs... | API: {self.api_url}")
        self.status_label.setStyleSheet("color: #666; padding: 4px;")
        main_layout.addWidget(self.status_label)

        # Create log display
        self.log_display = QTextEdit()
        self.log_display.setReadOnly(True)
        self.log_display.setFont(QFont("Courier", 10))
        self.log_display.setStyleSheet("""
            QTextEdit {
                background-color: #1e1e1e;
                color: #d4d4d4;
                border: 1px solid #555;
                border-radius: 4px;
                padding: 8px;
            }
        """)
        
        self.diagnostic_results_display = QTextEdit()
        self.diagnostic_results_display.setStyleSheet("""
            QTextEdit {
                background-color: #1e1e1e;
                color: #d4d4d4;
                border: 1px solid #555;
                border-radius: 4px;
                padding: 8px;
            }
        """)
        self.diagnostic_results_display.setReadOnly(True)

        horizontal_layout = QHBoxLayout()
        horizontal_layout.addWidget(self.log_display)
        horizontal_layout.addWidget(self.diagnostic_results_display)
        main_layout.addLayout(horizontal_layout)

def main():
    # Check if journalctl is available
    try:
        subprocess.run(["which", "journalctl"], capture_output=True, check=True)
    except subprocess.CalledProcessError:
        print("Error: journalctl is not available")
        sys.exit(1)

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setOrganizationName("LinuxDiagnostic")
    app.setApplicationName("DiagnosticViewer")

    # Apply dark stylesheet
    dark_stylesheet = """
    QMainWindow {
        background-color: #2b2b2b;
    }
    QGroupBox {
        color: #ffffff;
        border: 1px solid #555;
        border-radius: 5px;
        margin-top: 10px;
        padding-top: 10px;
    }
    QGroupBox::title {
        subcontrol-origin: margin;
        left: 10px;
        padding: 0 5px 0 5px;
    }
    QLabel {
        color: #ffffff;
    }
    QComboBox, QDateTimeEdit, QPushButton {
        background-color: #3b3b3b;
        color: #ffffff;
        border: 1px solid #555;
        border-radius: 3px;
        padding: 5px;
    }
    QComboBox:hover, QDateTimeEdit:hover, QPushButton:hover {
        border: 1px solid #777;
    }
    QComboBox::drop-down {
        border: none;
    }
    QCheckBox {
        color: #ffffff;
    }
    QToolBar {
        background-color: #353535;
        border: none;
        spacing: 5px;
        padding: 3px;
    }
    QToolBar QToolButton {
        color: #ffffff;
        padding: 5px 10px;
        border-radius: 3px;
    }
    QToolBar QToolButton:hover {
        background-color: #4a4a4a;
    }
    QToolBar QToolButton:checked {
        background-color: #5a5a5a;
    }
    QMenuBar {
        background-color: #3b3b3b;
        color: #ffffff;
    }
    QMenuBar::item:selected {
        background-color: #555;
    }
    QMenu {
        background-color: #3b3b3b;
        color: #ffffff;
    }
    QMenu::item:selected {
        background-color: #555;
    }
    QLineEdit {
        background-color: #3b3b3b;
        color: #ffffff;
        border: 1px solid #555;
        border-radius: 3px;
        padding: 5px;
    }
    QDialog {
        background-color: #2b2b2b;
    }
    """
    
    app.setStyleSheet(dark_stylesheet)
    viewer = DiagnosticViewer()
    viewer.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
