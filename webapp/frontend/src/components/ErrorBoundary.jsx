import { Component } from "react";
import { Crashed } from "../pages/Crashed.jsx";

/**
 * Catches unhandled render errors above the router and shows the crash screen.
 *
 * Wrapped round `<App />` in `main.jsx`, which is above `RouterProvider`, so
 * what it catches is a Wayside Table that never started: `ThemeProvider`, the
 * router's own construction, anything at module scope that threw on the way
 * in. A route's own render error does not reach here at all — a data router
 * catches that first and hands it to `RouteError` in App.jsx (#464).
 *
 * Both land on `Crashed`, which is the screen and lives with the other PUB-7
 * pages; this file is only the boundary. The `boot` prop is the one thing the
 * two callers disagree about, and it is the truth rather than a style: from up
 * here the app did not start, and "try again" means dropping the error and
 * rendering the tree again, not reloading a page that never painted.
 */
export default class ErrorBoundary extends Component {
  state = { hasError: false, message: null };

  static getDerivedStateFromError(error) {
    return { hasError: true, message: error?.message ?? null };
  }

  componentDidCatch(error, info) {
    console.error("[ErrorBoundary]", error, info);
  }

  handleReset = () => this.setState({ hasError: false, message: null });

  render() {
    if (!this.state.hasError) return this.props.children;

    return <Crashed boot said={this.state.message} onRetry={this.handleReset} />;
  }
}
