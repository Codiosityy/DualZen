"""
Mozilla LZ4 (mozLz4) session file codec for Zen Browser.

Handles reading and writing zen-sessions.jsonlz4 files, which use
Mozilla's custom LZ4 format: 8-byte magic header + 4-byte size + LZ4 block.
"""

import struct
import json
import os
import lz4.block

MOZLZ4_MAGIC = b'mozLz40\0'


def decode_mozlz4(filepath: str) -> dict:
    """
    Decode a Mozilla LZ4 compressed file into a Python dict.
    
    Args:
        filepath: Path to the .jsonlz4 file
        
    Returns:
        Parsed JSON as a dict
        
    Raises:
        ValueError: If the file doesn't have the mozLz4 magic header
        FileNotFoundError: If the file doesn't exist
    """
    with open(filepath, 'rb') as f:
        data = f.read()
    
    magic = data[:8]
    if magic != MOZLZ4_MAGIC:
        raise ValueError(f"Not a mozLz4 file. Got magic: {magic!r}")
    
    # Uncompressed size is stored as a 4-byte little-endian uint32
    uncompressed_size = struct.unpack('<I', data[8:12])[0]
    
    # Decompress the LZ4 block (everything after the 12-byte header)
    compressed = data[12:]
    decompressed = lz4.block.decompress(compressed, uncompressed_size=uncompressed_size)
    
    return json.loads(decompressed)


def encode_mozlz4(data: dict, filepath: str) -> None:
    """
    Encode a Python dict as a Mozilla LZ4 compressed file.
    
    Args:
        data: Dict to serialize and compress
        filepath: Output path for the .jsonlz4 file
    """
    # Serialize to JSON bytes
    json_bytes = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    
    # Compress with LZ4 block compression
    compressed = lz4.block.compress(json_bytes, store_size=False)
    
    # Build the mozLz4 file: magic + uncompressed_size + compressed_data
    uncompressed_size = struct.pack('<I', len(json_bytes))
    
    with open(filepath, 'wb') as f:
        f.write(MOZLZ4_MAGIC)
        f.write(uncompressed_size)
        f.write(compressed)


def copy_raw_session(src_path: str, dst_path: str) -> None:
    """
    Copy a raw session file (binary copy, no decode/encode).
    Used for simple full-replace import/export.
    """
    import shutil
    shutil.copy2(src_path, dst_path)


def get_session_summary(session: dict) -> dict:
    """
    Extract a human-readable summary from a decoded session.
    
    Returns:
        Dict with tab counts, workspace names, etc.
    """
    tabs = session.get('tabs', [])
    spaces = session.get('spaces', [])
    folders = session.get('folders', [])
    
    # Build workspace name lookup
    space_names = {s['uuid']: s['name'] for s in spaces}
    
    # Count tabs per workspace
    workspace_stats = {}
    for tab in tabs:
        ws_id = tab.get('zenWorkspace', 'unknown')
        ws_name = space_names.get(ws_id, 'Unknown')
        
        if ws_name not in workspace_stats:
            workspace_stats[ws_name] = {'total': 0, 'pinned': 0}
        
        workspace_stats[ws_name]['total'] += 1
        if tab.get('pinned'):
            workspace_stats[ws_name]['pinned'] += 1
    
    return {
        'total_tabs': len(tabs),
        'total_spaces': len(spaces),
        'total_folders': len(folders),
        'pinned_tabs': sum(1 for t in tabs if t.get('pinned')),
        'workspaces': workspace_stats,
        'space_names': [s['name'] for s in spaces],
    }
