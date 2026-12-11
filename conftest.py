import os
import sys

# Щоб `import app...` працював при запуску pytest із кореня проєкту.
sys.path.insert(0, os.path.dirname(__file__))
