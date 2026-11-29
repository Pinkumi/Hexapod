#!/usr/bin/env python3
"""Consulta dirigida de registros: no escribe PWM ni inicializa salidas."""
from pathlib import Path
import json
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from app.commissioning.manager import ServoTestManager


def main():
    root=Path(__file__).resolve().parents[1]
    manager=ServoTestManager(root/'config')
    status=manager.diagnose()
    report={k:status[k] for k in ('state','diagnostics','power','verified','output_may_hold')}
    print(json.dumps(report,indent=2))
    return 0 if status['diagnostics']['devices'] else 2


if __name__=='__main__':
    raise SystemExit(main())
