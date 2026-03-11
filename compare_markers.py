#!/usr/bin/env python3
"""
Improved Tumor Marker Comparison Script
Assumes PDFs come in pairs (same patient, different dates)
Uses fuzzy matching to verify pairs and date-based before/after ordering
Handles unequal marker counts by using the superset of markers
"""

import pandas as pd
import sys
import re
from pathlib import Path
from datetime import datetime
from difflib import SequenceMatcher

def parse_date(date_str):
    """Parse date string in DD/MM/YYYY format"""
    try:
        return datetime.strptime(date_str, "%d/%m/%Y")
    except:
        return None

def normalize_name(name):
    """Normalize name for comparison - remove punctuation, extra spaces, lowercase"""
    if pd.isna(name) or name == "UNKNOWN":
        return ""
    # Remove "Lab No" and everything after it
    name = re.sub(r'\s*Lab\s+No\.?\s*:?\s*\d+', '', name, flags=re.IGNORECASE)
    # Remove common titles and honorifics
    name = re.sub(r'\b(MR|MRS|MS|MISS|DR|PROF|DATO|DATIN|TAN SRI|DATUK|ENCIK|PUAN|CIK)\b\.?', '', name.upper())
    # Remove punctuation and extra spaces
    name = re.sub(r'[^\w\s]', '', name)
    name = re.sub(r'\s+', ' ', name).strip()
    return name

def names_are_similar(name1, name2, threshold=0.65):
    """Check if two names are likely the same person using fuzzy matching"""
    norm1 = normalize_name(name1)
    norm2 = normalize_name(name2)
    
    if not norm1 or not norm2:
        return True  # If either is empty/unknown, assume they match (same PDF batch)
    
    # Use SequenceMatcher for fuzzy matching
    similarity = SequenceMatcher(None, norm1, norm2).ratio()
    
    # Also check word overlap
    words1 = set(norm1.split())
    words2 = set(norm2.split())
    
    if len(words1) > 0 and len(words2) > 0:
        common_words = words1 & words2
        word_overlap = len(common_words) / max(len(words1), len(words2))
        
        # If high word overlap or high character similarity, consider them the same
        return similarity >= threshold or word_overlap >= 0.6
    
    return similarity >= threshold

def get_patient_blocks(df):
    """
    Group consecutive rows into patient blocks based on name and date changes.
    Assumes PDFs are processed sequentially, so consecutive blocks are likely pairs.
    """
    blocks = []
    current_block = []
    current_name = None
    current_date = None
    
    for idx, row in df.iterrows():
        name = row['patient_name']
        date = row['report_date']
        
        # Start a new block when name or date changes
        if current_name is None or current_date is None:
            current_name = name
            current_date = date
            current_block = [idx]
        elif name == current_name and date == current_date:
            # Same patient, same date - add to current block
            current_block.append(idx)
        else:
            # Different patient or date - save current block and start new one
            blocks.append(current_block)
            current_block = [idx]
            current_name = name
            current_date = date
    
    # Add the last block
    if current_block:
        blocks.append(current_block)
    
    return blocks

def create_comparison_table(input_file):
    """
    Create before/after comparison table from extracted tumor markers.
    Assumes PDFs come in pairs - consecutive blocks belong to the same patient.
    Uses dates to determine before/after ordering.
    Handles unequal marker counts by using the superset.
    """
    
    # Read the input Excel file
    df = pd.read_excel(input_file)
    
    # Parse dates
    df['date_parsed'] = df['report_date'].apply(parse_date)
    
    # Get patient blocks (each block = one report)
    blocks = get_patient_blocks(df)
    
    comparison_rows = []
    i = 0
    
    while i < len(blocks):
        block1_indices = blocks[i]
        block1 = df.loc[block1_indices]
        
        # Check if there's a next block to pair with
        if i + 1 < len(blocks):
            block2_indices = blocks[i + 1]
            block2 = df.loc[block2_indices]
            
            # Get patient names from both blocks
            name1 = block1.iloc[0]['patient_name']
            name2 = block2.iloc[0]['patient_name']
            
            # Verify they're the same patient using fuzzy matching
            if names_are_similar(name1, name2):
                # These are pairs! Now determine before/after using dates
                date1 = block1.iloc[0]['date_parsed']
                date2 = block2.iloc[0]['date_parsed']
                
                # Handle None dates - if one is None, assume the non-None date is "after"
                if date1 is None and date2 is None:
                    # Both dates unknown - assume first block is before
                    before_block = block1
                    after_block = block2
                elif date1 is None:
                    # date1 unknown, date2 known - put date2 as after
                    before_block = block1
                    after_block = block2
                elif date2 is None:
                    # date2 unknown, date1 known - put date1 as before
                    before_block = block1
                    after_block = block2
                elif date1 < date2:
                    before_block = block1
                    after_block = block2
                else:
                    before_block = block2
                    after_block = block1
                
                # Use the most complete patient name
                patient_name = max([name1, name2], key=len)
                
                # Use age from the most recent test
                age = after_block.iloc[0]['age']
                
                # Get all unique markers from both blocks (superset)
                markers_before = set(before_block['marker'].unique())
                markers_after = set(after_block['marker'].unique())
                all_markers = markers_before | markers_after
                
                # Create comparison for each marker
                for marker in sorted(all_markers):
                    # Get values from before block
                    before_rows = before_block[before_block['marker'] == marker]
                    if len(before_rows) > 0:
                        date_before = before_rows.iloc[0]['report_date']
                        value_before = before_rows.iloc[0]['result']
                    else:
                        date_before = ''
                        value_before = ''
                    
                    # Get values from after block
                    after_rows = after_block[after_block['marker'] == marker]
                    if len(after_rows) > 0:
                        date_after = after_rows.iloc[0]['report_date']
                        value_after = after_rows.iloc[0]['result']
                    else:
                        date_after = ''
                        value_after = ''
                    
                    comparison_rows.append({
                        'Patient Name': patient_name,
                        'Age': age,
                        'Marker': marker,
                        'Date Before': date_before,
                        'Value Before': value_before,
                        'Date After': date_after,
                        'Value After': value_after,
                        'Name Variations': ', '.join(sorted(set([name1, name2])))
                    })
                
                # Skip both blocks since we've processed them as a pair
                i += 2
                continue
        
        # If we reach here, this block has no pair
        # Add it as a single entry (before only)
        name = block1.iloc[0]['patient_name']
        age = block1.iloc[0]['age']
        
        for _, row in block1.iterrows():
            comparison_rows.append({
                'Patient Name': name,
                'Age': age,
                'Marker': row['marker'],
                'Date Before': row['report_date'],
                'Value Before': row['result'],
                'Date After': '',
                'Value After': '',
                'Name Variations': name
            })
        
        i += 1
    
    # Create DataFrame
    comparison_df = pd.DataFrame(comparison_rows)
    
    # Reorder columns
    if len(comparison_df) > 0:
        comparison_df = comparison_df[[
            'Patient Name', 'Age', 'Marker', 
            'Date Before', 'Value Before', 
            'Date After', 'Value After',
            'Name Variations'
        ]]
    
    return comparison_df

def main():
    if len(sys.argv) < 2:
        print("Usage: python compare_markers_improved.py <input_excel_file>")
        print("\nExample: python compare_markers_improved.py tumour_markers_corrected.xlsx")
        sys.exit(1)
    
    input_file = Path(sys.argv[1])
    
    if not input_file.exists():
        print(f"Error: File not found: {input_file}")
        sys.exit(1)
    
    print(f"Processing: {input_file.name}")
    
    # Create comparison table
    comparison_df = create_comparison_table(input_file)
    
    # Output to new Excel file
    output_file = "tumour_markers_comparison.xlsx"
    comparison_df.to_excel(output_file, index=False)
    
    print("="*80)
    print(f"✓ Successfully created comparison table")
    print(f"  Total comparisons: {len(comparison_df)}")
    
    # Count how many have both before and after values
    complete_pairs = comparison_df[(comparison_df['Date After'] != '') & (comparison_df['Value After'] != '')]
    print(f"  Complete pairs (before & after): {len(complete_pairs)}")
    
    # Count how many only have before values
    before_only = comparison_df[(comparison_df['Date After'] == '') | (comparison_df['Value After'] == '')]
    print(f"  Before only: {len(before_only)}")
    
    # Show name variations if any were found
    variations = comparison_df[comparison_df['Name Variations'].str.contains(',', na=False)]
    if len(variations) > 0:
        print(f"\n🔍 Found {len(variations.groupby('Patient Name'))} patients with name variations:")
        for patient_name in variations['Patient Name'].unique():
            patient_variations = variations[variations['Patient Name'] == patient_name].iloc[0]
            print(f"  • {patient_name}")
            print(f"    Variations: {patient_variations['Name Variations']}")
    
    print(f"\nOutput file: {output_file}")
    print("="*80)
    
    # Display preview (first 20 rows)
    print("\n📊 COMPARISON TABLE PREVIEW (first 20 rows):")
    print("-"*80)
    print(comparison_df.head(20).to_string(index=False))
    print("-"*80)

if __name__ == "__main__":
    main()
    