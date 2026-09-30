// The sheet engine in the browser (lane 11, #737; contract §3.4, §3.9).
//
// A port of the server's `app/sheets/` evaluator, used to recompute a sheet
// live while someone edits it. The server is authoritative: every save
// response's `values` replace what was computed here. Both implementations
// pass the same fixtures (`webapp/backend/app/sheets/conformance/`).
//
//   compileDefinition(definition, {digest})  -> CompiledDefinition (cached)
//   evaluate(definition | compiled, sheet, {reference, ext, digest})
//     -> {values, derivations, absent, errors}
//   compileExpr / evaluateInContext           the expression language alone
//   readRoll / diceProps / describeRoll / parseDice   dice for display only
//                                                     (the server rolls, D85)

export {
  CompiledDefinition,
  compileDefinition,
  evaluate,
  globMatch,
  valuesEqual,
} from "./evaluate.js";
export {
  ERROR_CODES,
  Expr,
  ExprError,
  FUNCTIONS,
  MAX_DEPTH,
  MAX_LENGTH,
  RepeatBinding,
  compileExpr,
  evaluateInContext,
  formatNumber,
  normalise,
  substituteText,
  toText,
  truthy,
} from "./expr.js";
export { describeRoll, diceProps, parseDice, parseNotation, readRoll } from "./dice-display.js";
