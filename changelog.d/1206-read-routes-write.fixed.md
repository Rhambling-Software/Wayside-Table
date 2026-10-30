- **[webapp] Two reads no longer write.** The character-creations list
  ("Carry on with ...") only hides creations left untouched for 30 days instead
  of deleting them while it lists, and a page's picture stored publicly before
  #894 is served where it is instead of being moved on read. A daily
  background task now deletes the stale creations, and another moves the old
  pictures into the private store; both are safe to repeat. The only
  remaining GETs that write are the two sign-in callbacks and the content-pack
  exports (#1206).
