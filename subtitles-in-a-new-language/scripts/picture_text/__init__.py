"""Parts of the tools that read text from a film.

Used by read_burned_subtitles.py:
  strips      the regions, and the one pass through the film that finds the subtitles in them
  over_film   finds subtitles drawn over the moving film
  on_black    finds subtitles on plain black
  found       one subtitle that was found, with its averaged picture
  opinions    what the readers see in it, and which text is chosen
  unread      letters that nobody can read: do they stand where a subtitle may be?
  doubtful    the list and the sheets of places worth a look

Used by read_screen_text.py:
  screen      from readings of single frames to a list of signs, captions and cards
  limits      their exact first and last frame

Used by inspect_source.py:
  zones       black bars, and the places where text keeps appearing
  guess       which language is a text in?

Used by all:
  lines       readings of one picture -> lines of text; are two readings the same text?
  pattern     the edges of letters: where has a text appeared, in which frames is it visible?
  sampling    a quick look at a film: pictures from evenly spread moments
  options     checks of command line options
  work        reading ahead, and a journal that lets interrupted work continue
"""
