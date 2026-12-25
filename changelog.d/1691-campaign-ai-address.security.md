- **[webapp] A campaign's own AI address is checked where it leads, not only as
  it is written.** Wayside Table doesn't connect when the name leads to a private
  or local address, unless your server's settings allow it. If a group uses an
  AI server on your own network by name, set `ALLOW_PRIVATE_SERVICE_URLS=true`
  or add the name to `TRUSTED_INTERNAL_SERVICE_HOSTS`. (#1691)
