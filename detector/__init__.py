"""detector/__init__.py"""
from detector.freq_tools import *
from detector.classifier import *
# FIX17: import * underscore'lı isimleri DISARI VERMEZ — processor/text_helpers
# satır 217'de `from content_detector import _tr_freq_score, _en_freq_score`
# yapıyor ve ImportError → except pass ile TR-frekans katmanı sessizce ölüyordu.
from detector.freq_tools import _tr_freq_score, _en_freq_score
