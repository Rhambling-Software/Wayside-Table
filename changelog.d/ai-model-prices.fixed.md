- **[webapp] AI cost estimates use the price of the model that ran.** The price
  table matched on the start of a model's name, so a newer model was priced as
  the older one its name begins with, sometimes many times too low. Names now
  have to match, a longer prompt is charged at the vendor's higher rate where
  there is one, and the prices were read again on 24 December 2026. Runs already
  recorded keep the estimate they were given. (#1711)
