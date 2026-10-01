- **[webapp] A sheet no longer says "Someone else changed this sheet" about
  your own save (#737).** Leaving a sheet, or a character being started, in
  the moment its changes were being saved kept a copy of them on the device;
  coming back, that copy was sent again and refused as a change made
  elsewhere. What the server already holds is now let go of, and only what is
  really still unsaved is put back.
- **[webapp] A character who has left the party stops collecting its XP
  (#737).** A retired character's sheet went on counting every award to the
  party, and said a level was waiting. Their own awards are still theirs.
- **[webapp] Each "Choose from the loaded content" on Start a character says
  what it chooses (#737).** The Ancestry step had three buttons with one
  name; a screen reader now hears which is the ancestry's, the heritage's
  and the ancestry feat's.
