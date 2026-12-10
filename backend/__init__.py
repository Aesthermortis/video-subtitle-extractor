import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(BASE_DIR), 'dependencies'))
os.environ['KMP_DUPLICATE_LIB_OK'] = 'True'
