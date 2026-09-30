- **[webapp] A raw `DELETE FROM campaigns` no longer fails when a quest
  objective was done in one of the campaign's sessions (#943).** The objective
  was reached by a cascade through its quest and a SET NULL through the
  session in one statement; its quest foreign key is now deferred to commit.
  The demo seed's delete-order workaround for it is gone.
