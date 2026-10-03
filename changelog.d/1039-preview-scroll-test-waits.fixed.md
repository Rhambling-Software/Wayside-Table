- **[webapp] A flaky Preview test waits for the scroll it asserts (#1039).**
  The test for bringing the preview panel into view a second time checked the
  call on the line after the entry's text appeared, which on a busy CI runner
  is before the effect that makes the call has run. Test only.
