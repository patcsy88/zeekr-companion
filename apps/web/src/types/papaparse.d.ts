/**
 * The part of papaparse 5.7.2 that src/lib/chargerCsv.ts calls. papaparse ships no types of its
 * own, and a second package (@types/papaparse) would be a second dependency for one function, so
 * this declares only what is used. It matches papaparse's documented `parse(string, config)`.
 */
declare module 'papaparse' {
  export interface ParseError {
    /** `Quotes` is the only type this app acts on. */
    type: string;
    code: string;
    message: string;
    row?: number;
  }

  export interface ParseResult {
    /** One array of cell texts per record (`header: false`). */
    data: string[][];
    errors: ParseError[];
  }

  export interface ParseConfig {
    /** Always passed: when it is empty papaparse guesses the delimiter, and this app never lets it. */
    delimiter: string;
    quoteChar?: string;
    escapeChar?: string;
    header?: false;
    dynamicTyping?: false;
    skipEmptyLines?: false;
  }

  export function parse(input: string, config: ParseConfig): ParseResult;

  const Papa: { parse: typeof parse };
  export default Papa;
}
