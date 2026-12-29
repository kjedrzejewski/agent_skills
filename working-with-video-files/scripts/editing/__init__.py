"""Parts of edit_video.py, one subject in each.

film              what a result consists of: sources, pieces, tracks, labels
cut_list          from the JSON list to a film
look              how a picture is stored, and whether sources can be joined as they are
packets           what is inside a picture stream: frames in file order, places where decoding can start
parts             the plan of the picture: what is copied and what is encoded
picture           files of the picture: copying to the packet
encoding          files of the picture: joins that match the source, or everything encoded
sound             sound cut to the sample
styled            styled subtitles (ASS) taken apart, so that several files can become one
subtitle_tracks   subtitles at their new times, labels
joining           the finished MKV with chapters and fonts
checking          the finished file compared with its sources; check_pictures looks at the joins
"""
