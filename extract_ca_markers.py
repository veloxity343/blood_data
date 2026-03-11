#!/usr/bin/env python3
"""
Tumour Marker Extraction Script
Handles OCR issues and various line formats from Gnosis Laboratories PDF reports
"""

import pdfplumber
import pandas as pd
import re
import sys
from pathlib import Path
from datetime import datetime

def clean_doubled_digits(text):
    """Clean OCR artifacts like '44..449933' -> '4.493' or '55..11' -> '5.1'"""
    # Replace multiple dots with single dot
    text = re.sub(r'\.{2,}', '.', text)
    
    # Handle doubled digits: replace consecutive same digits with single digit
    result = []
    i = 0
    while i < len(text):
        char = text[i]
        if char.isdigit():
            # Count consecutive occurrences of the same digit
            count = 1
            while i + count < len(text) and text[i + count] == char:
                count += 1
            # Use just one instance
            result.append(char)
            i += count
        else:
            result.append(char)
            i += 1
    
    return ''.join(result)

def extract_patient_info(text):
    """Extract patient demographics from PDF text"""
    patient_match = re.search(r"Patient Name\s*:\s*(.+?)(?:\n|Lab No:)", text)
    patient_name = patient_match.group(1).strip() if patient_match else "UNKNOWN"
    
    date_match = re.search(r"Reported\s*:\s*(\d{2}/\d{2}/\d{4})", text)
    report_date = date_match.group(1) if date_match else "UNKNOWN"
    
    # Extract DOB from IC number (Malaysian format: YYMMDD-XX-XXXX)
    ic_match = re.search(r"IC No / Passport\s*:\s*(\d{6})-\d{2}-\d{4}", text)
    age = "UNKNOWN"
    dob = "UNKNOWN"
    
    if ic_match:
        ic_dob = ic_match.group(1)
        yy, mm, dd = int(ic_dob[:2]), ic_dob[2:4], ic_dob[4:6]
        full_year = 1900 + yy if yy >= 50 else 2000 + yy
        dob = f"{dd}/{mm}/{full_year}"
        
        if report_date != "UNKNOWN":
            try:
                report_dt = datetime.strptime(report_date, "%d/%m/%Y")
                birth_dt = datetime.strptime(dob, "%d/%m/%Y")
                age = report_dt.year - birth_dt.year
                if (report_dt.month, report_dt.day) < (birth_dt.month, birth_dt.day):
                    age -= 1
            except:
                pass
    
    return patient_name, age, dob, report_date

def extract_tumour_markers(pdf_path):
    """Extract tumour marker data from PDF"""
    # Whitelist of tumor markers to extract
    ALLOWED_MARKERS = {
        "Alpha-Fetoprotein (AFP)",
        "Alpha-Fetoprotein",
        "AFP",
        "Carcino-Embryonic Ag (CEA)",
        "Carcino-Embryonic Ag",
        "CEA",
        "Acid Phosphatase, Prostatic",
        "Acid Phosphatase",
        "Prostatic Specific Ag (PSA)",
        "Prostatic Specific Ag",
        "PSA",
        "PSA, Free",
        "Free PSA",
        "CA 19-9",
        "CA 125",
        "CA 15-3",
        "CA 72-4"
    }
    
    rows = []
    
    with pdfplumber.open(pdf_path) as pdf:
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
        
        patient_name, age, dob, report_date = extract_patient_info(text)
        
        lines = text.split('\n')
        
        # Find tumor markers section by looking for the section header
        # The actual section header has Chinese characters and is not part of a longer description
        tumor_marker_start = -1
        for i, line in enumerate(lines):
            # Clean doubled characters and check for TUMOUR MARKERS header
            line_clean = re.sub(r'(.)\1+', r'\1', line)
            line_upper = line_clean.upper()
            
            # Look for TUMOUR MARKERS section header (not in package description)
            # Actual headers are short lines with Chinese characters, not long descriptions
            if (('TUMOUR' in line_upper or 'TUMOR' in line_upper) and 
                'MARKER' in line_upper and
                len(line_clean) < 80 and  # Headers are short
                ('腫' in line or '瘤' in line)):  # Has Chinese characters
                tumor_marker_start = i + 1  # Start from next line after header
                print(f"Found TUMOUR MARKERS section at line {i}")
                break
        
        if tumor_marker_start == -1:
            print(f"Warning: No tumor markers found in {pdf_path.name}")
            return rows
        
        # Find end of TUMOUR MARKERS (stop at next section)
        tumor_marker_end = tumor_marker_start + 20
        for i in range(tumor_marker_start, min(tumor_marker_start + 30, len(lines))):
            line_upper = lines[i].upper()
            # Stop at next major section
            if re.search(r'I+M+U+N+O+.*S+E+R+O+L+O+G+Y', line_upper):
                tumor_marker_end = i
                print(f"Tumor markers section ends at line {i}")
                break
        
        # Get tumor marker lines
        tumor_marker_lines = lines[tumor_marker_start:tumor_marker_end]
        
        # Pattern that handles:
        # - Line number, marker name, optional Chinese, result, optional arrow (separated), unit, reference
        pattern = re.compile(
            r'^(\d+)\s+'  # Line number
            r'([A-Za-z][\w\s\-,\./\(\)]+?)'  # Marker name
            r'(?:\s+[^\x00-\x7F]+)?'  # Optional Chinese
            r'\s+([\d.<>]+|Non-?\s*Reactive)'  # Result value
            r'\s*([\u2191\u2193]?)'  # Optional arrow (up/down)
            r'\s+([a-zA-Z/%]+|index|\-)'  # Unit
            r'\s+(.+)$'  # Reference range
        )
        
        i = 0
        while i < len(tumor_marker_lines):
            line = tumor_marker_lines[i].strip()
            
            if not line or 'result should be interpreted' in line.lower():
                i += 1
                continue
            
            match = pattern.match(line)
            if match:
                line_num, marker_name, result, arrow, unit, reference = match.groups()
                
                # Check next line for marker acronym like "(CEA)"
                if i + 1 < len(tumor_marker_lines):
                    next_line = tumor_marker_lines[i + 1].strip()
                    if re.match(r'^\([A-Z\-\s]+\)$', next_line):
                        marker_name = f"{marker_name.strip()} {next_line}"
                        i += 1
                
                # Clean the result
                if 'Reactive' in result:
                    result_clean = result.replace('- ', '-')
                    is_high = False
                    is_low = False
                else:
                    result_clean = clean_doubled_digits(result)
                    is_high = arrow == '\u2191'  # ↑
                    is_low = arrow == '\u2193'   # ↓
                
                # Clean marker name (remove ALL Chinese/non-ASCII chars)
                marker_name = re.sub(r'[^\x00-\x7F]+', '', marker_name).strip()
                # Clean up any extra spaces
                marker_name = ' '.join(marker_name.split())
                # Remove trailing dashes, empty parentheses, and extra spaces
                marker_name = re.sub(r'\s*-\s*$', '', marker_name)
                marker_name = re.sub(r'\s*\(\s*\)\s*', '', marker_name)
                # Remove orphaned text fragments before '(' like "EB(" from Chinese removal
                marker_name = re.sub(r'\s+[A-Z]{1,3}\($', '', marker_name)
                # Remove duplicate patterns (works for both numbers and words)
                # Handles: "CA 19-9 19-9" -> "CA 19-9", "CA 125 125" -> "CA 125", "C3 C3" -> "C3"
                marker_name = re.sub(r'\b(\w+(?:-\w+)?)\s+\1\b', r'\1', marker_name)
                # Handle cases like "Anti-dsDNA DNA" -> "Anti-dsDNA" (last part of hyphenated word repeated)
                marker_name = re.sub(r'(\w+-\w+)(\w+)\s+\2\b', r'\1\2', marker_name)
                marker_name = re.sub(r'\s+', ' ', marker_name).strip()
                
                # Check if marker is in the allowed list
                marker_matched = False
                for allowed in ALLOWED_MARKERS:
                    if allowed.lower() in marker_name.lower() or marker_name.lower() in allowed.lower():
                        marker_matched = True
                        break
                
                if not marker_matched:
                    i += 1
                    continue
                
                rows.append({
                    "patient_name": patient_name,
                    "age": age,
                    "report_date": report_date,
                    "marker": marker_name,
                    "result": result_clean
                })
            
            i += 1
    
    return rows

def main():
    if len(sys.argv) < 2:
        print("Usage: python script.py <pdf_file> [pdf_file2] ...")
        sys.exit(1)
    
    pdf_paths = [Path(p) for p in sys.argv[1:]]
    all_rows = []
    
    for pdf_path in pdf_paths:
        if not pdf_path.exists():
            print(f"Error: File not found: {pdf_path}")
            continue
        
        print(f"Processing: {pdf_path.name}")
        rows = extract_tumour_markers(pdf_path)
        all_rows.extend(rows)
        print(f"  Extracted {len(rows)} tumor markers\n")
    
    if not all_rows:
        print("No tumor marker data extracted!")
        sys.exit(1)
    
    df = pd.DataFrame(all_rows)
    
    # Keep only required columns
    df = df[["patient_name", "age", "report_date", "marker", "result"]]
    
    # Output files
    output_excel = "tumour_markers_corrected.xlsx"
    output_csv = "tumour_markers_corrected.csv"
    
    df.to_excel(output_excel, index=False)
    df.to_csv(output_csv, index=False)
    
    print("="*80)
    print(f"✓ Successfully extracted {len(df)} tumor marker records")
    print(f"  Patient: {df['patient_name'].iloc[0]} (Age: {df['age'].iloc[0]})")
    print(f"\nOutput files:")
    print(f"  • {output_excel}")
    print(f"  • {output_csv}")
    print("="*80)
    
    # Display results table
    print("\n📊 TUMOR MARKERS EXTRACTED:")
    print("-"*80)
    print(f"{'Marker':<40} {'Result':>12}")
    print("-"*80)
    
    for _, row in df.iterrows():
        print(f"{row['marker']:<40} {row['result']:>12}")

if __name__ == "__main__":
    main()
    