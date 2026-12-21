/** Vite turns an import that ends in ?url into the address of the built file. */
declare module '*?url' {
  const address: string;
  export default address;
}

/** Vite turns an import that ends in ?raw into the text of the file. */
declare module '*?raw' {
  const text: string;
  export default text;
}
