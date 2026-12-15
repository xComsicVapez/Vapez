"""Adds a segment index (sidx box) to MediaMTX fragmented MP4 recordings while serving them.

MediaMTX writes one moof/mdat fragment per second and no index. Without one, browsers read the
start of every fragment before playing, which is hundreds of round trips for a 10 minute
recording and takes minutes over Tailscale. A sidx box placed right after moov lists every
fragment's size and duration so the browser can start playing and seek straight away.

The file itself is never changed: the index is spliced in on the fly. MediaMTX sets
default-base-is-moof, so sample data offsets are relative to each moof and stay valid when
bytes are inserted before the first fragment.
"""

import struct

TFHD_BASE_DATA_OFFSET = 0x000001
TFHD_DEFAULT_SAMPLE_DURATION = 0x000008
TRUN_DATA_OFFSET = 0x000001
TRUN_FIRST_SAMPLE_FLAGS = 0x000004
TRUN_SAMPLE_DURATION = 0x000100
TRUN_SAMPLE_SIZE = 0x000200
TRUN_SAMPLE_FLAGS = 0x000400
TRUN_SAMPLE_CTO = 0x000800

# starts_with_SAP=1, SAP_type=1 (every MediaMTX fragment starts on a keyframe).
SAP_KEYFRAME = 0x90000000


class Index:
    def __init__(self, head_end, sidx, file_size):
        self.head_end = head_end
        self.sidx = sidx
        self.file_size = file_size
        self.virtual_size = file_size + len(sidx)

    def read(self, f, start, end, chunk_size=1024 * 1024):
        """Yields bytes start..end (inclusive) of the file as if the sidx box were part of it."""
        pos = start
        while pos <= end:
            if pos < self.head_end:
                f.seek(pos)
                data = f.read(min(chunk_size, self.head_end - pos, end - pos + 1))
            elif pos < self.head_end + len(self.sidx):
                offset = pos - self.head_end
                data = self.sidx[offset:offset + min(chunk_size, end - pos + 1)]
            else:
                f.seek(pos - len(self.sidx))
                data = f.read(min(chunk_size, end - pos + 1))
            if not data:
                return
            yield data
            pos += len(data)


def _boxes(f, start, end):
    """Yields (offset, type, size, header_size) for the boxes between start and end."""
    pos = start
    while pos + 8 <= end:
        f.seek(pos)
        header = f.read(16)
        if len(header) < 8:
            return
        size, box_type = struct.unpack(">I4s", header[:8])
        header_size = 8
        if size == 1:
            if len(header) < 16:
                return
            size = struct.unpack(">Q", header[8:16])[0]
            header_size = 16
        elif size == 0:
            size = end - pos
        if size < header_size or pos + size > end:
            return
        yield pos, box_type, size, header_size
        pos += size


def _child(f, offset, size, header_size, wanted):
    for child in _boxes(f, offset + header_size, offset + size):
        if child[1] == wanted:
            return child
    return None


def _full_box(f, box):
    """Returns (version, flags, payload_offset) of a full box."""
    f.seek(box[0] + box[3])
    version_flags = struct.unpack(">I", f.read(4))[0]
    return version_flags >> 24, version_flags & 0xFFFFFF, box[0] + box[3] + 4


def _video_track(f, moov):
    """Returns (track_id, timescale) of the only track, or None if there isn't exactly one."""
    traks = [b for b in _boxes(f, moov[0] + moov[3], moov[0] + moov[2]) if b[1] == b"trak"]
    if len(traks) != 1:
        return None
    trak = traks[0]
    tkhd = _child(f, trak[0], trak[2], trak[3], b"tkhd")
    mdia = _child(f, trak[0], trak[2], trak[3], b"mdia")
    if not tkhd or not mdia:
        return None
    mdhd = _child(f, mdia[0], mdia[2], mdia[3], b"mdhd")
    if not mdhd:
        return None

    version, _, payload = _full_box(f, tkhd)
    f.seek(payload + (16 if version == 1 else 8))
    track_id = struct.unpack(">I", f.read(4))[0]

    version, _, payload = _full_box(f, mdhd)
    f.seek(payload + (16 if version == 1 else 8))
    timescale = struct.unpack(">I", f.read(4))[0]
    if timescale == 0:
        return None
    return track_id, timescale


def _fragment_timing(f, moof, track_id):
    """Returns (base_decode_time, duration) of the track's samples in one moof, or None."""
    for traf in _boxes(f, moof[0] + moof[3], moof[0] + moof[2]):
        if traf[1] != b"traf":
            continue
        tfhd = _child(f, traf[0], traf[2], traf[3], b"tfhd")
        tfdt = _child(f, traf[0], traf[2], traf[3], b"tfdt")
        if not tfhd or not tfdt:
            return None
        _, tfhd_flags, payload = _full_box(f, tfhd)
        f.seek(payload)
        if struct.unpack(">I", f.read(4))[0] != track_id:
            continue
        default_duration = 0
        if tfhd_flags & TFHD_BASE_DATA_OFFSET:
            # Absolute data offsets would point to the wrong place once sidx is inserted.
            return None
        if tfhd_flags & TFHD_DEFAULT_SAMPLE_DURATION:
            skip = 4 if tfhd_flags & 0x000002 else 0
            f.seek(payload + 4 + skip)
            default_duration = struct.unpack(">I", f.read(4))[0]

        version, _, payload = _full_box(f, tfdt)
        f.seek(payload)
        base = struct.unpack(">Q" if version == 1 else ">I", f.read(8 if version == 1 else 4))[0]

        duration = 0
        for trun in _boxes(f, traf[0] + traf[3], traf[0] + traf[2]):
            if trun[1] != b"trun":
                continue
            _, flags, payload = _full_box(f, trun)
            f.seek(payload)
            count = struct.unpack(">I", f.read(4))[0]
            header = (4 if flags & TRUN_DATA_OFFSET else 0) + (4 if flags & TRUN_FIRST_SAMPLE_FLAGS else 0)
            if not flags & TRUN_SAMPLE_DURATION:
                duration += count * default_duration
                continue
            fields = sum(4 for bit in (TRUN_SAMPLE_DURATION, TRUN_SAMPLE_SIZE, TRUN_SAMPLE_FLAGS,
                                       TRUN_SAMPLE_CTO) if flags & bit)
            f.seek(payload + 4 + header)
            table = f.read(count * fields)
            if len(table) < count * fields:
                return None
            for i in range(count):
                duration += struct.unpack_from(">I", table, i * fields)[0]
        return base, duration
    return None


def build_sidx(track_id, timescale, earliest, references):
    """references: list of (referenced_size, duration)."""
    body = struct.pack(">IIIQQHH", 1 << 24, track_id, timescale, earliest, 0, 0, len(references))
    body += b"".join(struct.pack(">III", size, duration, SAP_KEYFRAME) for size, duration in references)
    return struct.pack(">I4s", 8 + len(body), b"sidx") + body


def build_index(path, partial=False):
    """Returns an Index for a MediaMTX recording, or None if it can't be indexed safely.

    With partial set, a recording that is still being written is indexed up to its last
    complete fragment, and the Index presents the file as ending there.
    """
    with open(path, "rb") as f:
        f.seek(0, 2)
        file_size = f.tell()
        boxes = list(_boxes(f, 0, file_size))
        if partial:
            if len(boxes) > 2 and boxes[-1][1] == b"moof":
                boxes.pop()
            if boxes:
                file_size = boxes[-1][0] + boxes[-1][2]
        if len(boxes) < 4 or boxes[0][1] != b"ftyp" or boxes[1][1] != b"moov":
            return None
        if boxes[-1][0] + boxes[-1][2] != file_size:
            return None
        moov = boxes[1]
        track = _video_track(f, moov)
        if track is None:
            return None
        track_id, timescale = track

        fragments = boxes[2:]
        while fragments and fragments[-1][1] in (b"mfra", b"free", b"skip"):
            fragments.pop()
        if not fragments or len(fragments) % 2 or len(fragments) // 2 > 0xFFFF:
            return None
        timings = []
        sizes = []
        for moof, mdat in zip(fragments[0::2], fragments[1::2]):
            if moof[1] != b"moof" or mdat[1] != b"mdat":
                return None
            timing = _fragment_timing(f, moof, track_id)
            if timing is None:
                return None
            size = moof[2] + mdat[2]
            if size >= 1 << 31:
                return None
            timings.append(timing)
            sizes.append(size)

    references = []
    for i, (base, duration) in enumerate(timings):
        if i + 1 < len(timings):
            duration = timings[i + 1][0] - base
        if duration < 0 or duration >= 1 << 32:
            return None
        references.append((sizes[i], duration))

    head_end = moov[0] + moov[2]
    return Index(head_end, build_sidx(track_id, timescale, timings[0][0], references), file_size)
