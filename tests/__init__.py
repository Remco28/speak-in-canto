import os

# Importing app builds the real services; keep tests from loading the
# dictionary in the background.
os.environ.setdefault("CANTO_NO_WARM", "1")
