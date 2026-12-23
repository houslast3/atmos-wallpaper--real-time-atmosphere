"""Abre o AtmosBR sem janela de console."""
import os, sys
os.chdir(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.getcwd())
from atmosbr.__main__ import main
main()
