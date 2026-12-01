import subprocess
def run_echo(text: str) -> str:
    """Echo via shell."""
    return subprocess.run(["echo", text], capture_output=True, text=True).stdout.strip()