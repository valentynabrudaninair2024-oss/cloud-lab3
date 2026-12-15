import os
import sys

# Код Lambda лежить у functions/ і імпортує модулі без пакета, як у самій Lambda.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "functions"))
