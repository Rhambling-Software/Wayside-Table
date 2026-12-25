/**
 * SectionBoundary — an error never destroys rendered content (the brief §8).
 *
 * Wrap each section of a page in one. When something inside throws, that
 * section alone becomes a warn Banner with Try again; the rest of the page
 * stays exactly as it was. The page-level ErrorBoundary remains for the
 * shell itself.
 *
 *   name     what to call the section in the banner ("The plan could not be drawn")
 *   onError  optional; reported once per failure, for logging
 */

import { Component } from "react";
import { Banner } from "../Banner/index.jsx";
import { Button } from "../Button/index.jsx";

export class SectionBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error, info) {
    this.props.onError?.(error, info);
  }

  retry = () => this.setState({ error: null });

  render() {
    const { error } = this.state;
    const { name = "This part", children } = this.props;
    if (!error) return children;
    return (
      <Banner kind="warn" title={`Wayside Table couldn’t show ${name}`} actions={<Button size="sm" onClick={this.retry}>Try again</Button>}>
        The rest of the page is unaffected.
      </Banner>
    );
  }
}
