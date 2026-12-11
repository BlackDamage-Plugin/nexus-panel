"""content_detector.py — SHIM"""
import sys,os
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from detector import *  # noqa
# FIX17: underscore'lı isimler import * ile gelmiyor — explicit yeniden dışa aktar
from detector import _tr_freq_score, _en_freq_score  # noqa
