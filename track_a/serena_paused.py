"""Serena 2.1.0 with one change: a pause before it asks its Java server for references.

Used only by serena_notes.py, for a diagnosis. Never scored as Serena. Run with Serena's own Python:
    D:\\cgb-data\\tools\\serena\\2.1.0\\Scripts\\python.exe track_a\\serena_paused.py <serena's arguments>
"""
import time

from serena.cli import top_level
from solidlsp.language_servers.eclipse_jdtls import EclipseJDTLS

PAUSE = 0.5  # seconds. 0.25 was enough in the test that found the race
ask_at_once = EclipseJDTLS._send_references_request


def ask_after_a_pause(self, *args, **kwargs):
    time.sleep(PAUSE)  # the file was opened a moment ago; let the server read it
    return ask_at_once(self, *args, **kwargs)


EclipseJDTLS._send_references_request = ask_after_a_pause

if __name__ == "__main__":
    top_level()
