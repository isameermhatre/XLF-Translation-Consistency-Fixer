# XLF Translation Consistency Fixer

A Python-based desktop utility designed to identify and fix inconsistent translations in XLIFF (XLF) files while preserving the original XML structure.

## Overview

When the same source text appears multiple times in an XLIFF file, its target translations may differ. This tool helps localization professionals review those inconsistencies, select the preferred translation, and apply corrections to matching segments.

## Key Features

- **Translation consistency checks:** Identify repeated source strings with different target translations.
- **XML-preserving corrections:** Replace target content while retaining inline tags and XML structure.
- **Whitespace validation:** Highlight leading and trailing whitespace mismatches with clear green and red indicators.
- **Structural QA:** Check inline-tag consistency and other structural differences.
- **Translation review:** Select the preferred translation before applying corrections.
- **TM score filtering:** Focus on segments with a 100% TM score.
- **User-friendly interface:** Review and correct translation inconsistencies through a Tkinter desktop interface.

## Technology Stack

- Python
- Tkinter
- XML parsing (Expat)
- Python Standard Library

## How to Run

1. Install Python 3.
2. Download or clone this repository.
3. Open a terminal in the project folder.
4. Run:

```bash
python XLF_Translation_Consistency_Fixer.py
```

## Important Notes

- Always keep a backup of your original XLIFF files.
- Automated checks identify structural and whitespace differences; they do not guarantee translation accuracy or linguistic correctness.
- Review all suggested corrections before using the output in production.
- Do not upload confidential or customer-sensitive files to external comparison services.

## Version

**v2.0.2**

Developed as an independent automation project to simplify repetitive localization QA activities.