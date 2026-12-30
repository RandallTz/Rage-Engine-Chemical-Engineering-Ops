type Row={message:string};
/** Every notice that Python publishes with a compiled derived execution, in publication order. */
export const derivedNotices=(derived?:{contactPowers?:Row[];shaftTorques?:Row[];flowLaws?:Row[]}):string[]=>
  [...derived?.contactPowers??[],...derived?.shaftTorques??[],...derived?.flowLaws??[]].map(row=>row.message);
