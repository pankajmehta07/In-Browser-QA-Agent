from rich.console import Console
from rich.theme import Theme
from contextvars import ContextVar

LOG_REDACTOR = ContextVar('native_cli_log_redactor', default=None)

def _safe(message):
    redact = LOG_REDACTOR.get()
    return redact(message) if redact else message

custom_theme = Theme({
    "info":    "cyan",
    "success": "bold green",
    "warning": "bold yellow",
    "error":   "bold red",
    "step":    "bold blue",
    "dim":     "dim white",
})

console = Console(theme = custom_theme)

def log_info(message:str):
    console.print(f"[info]ℹ {_safe(message)}[/info]")

def log_success(message:str):
    console.print(f"[success]✓ {_safe(message)}[/success]")

def log_warning(message:str):
    console.print(f"[warning]⚠ {_safe(message)}[/warning]")

def log_error(message:str):
    console.print(f"[error]✗ {_safe(message)}[/error]")

def log_step(step:int, message:str):
    console.print(f"[step]→ Step {step}: {_safe(message)}[/step]")

def log_dim(message:str):
    console.print(f"[dim] {_safe(message)}[/dim]")
