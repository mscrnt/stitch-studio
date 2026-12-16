/** Vite turns an import that ends in ?url into the address of the built file. */
declare module '*?url' {
  const address: string;
  export default address;
}
