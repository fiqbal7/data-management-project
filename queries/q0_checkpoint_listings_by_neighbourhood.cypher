// Q0 (checkpoint, raw data) - Airbnb supply and asking price by neighbourhood.
// Raw price is text such as "$1,234.00": it is parsed here only for a first look;
// proper cleaning (plausible range, short-term stays, entire homes) is done in STEP 4.
MATCH (l:Listing)-[:IN_NEIGHBOURHOOD]->(n:Neighbourhood)
WITH n, l, toFloat(replace(replace(l.price, '$', ''), ',', '')) AS price
RETURN n.name                                   AS neighbourhood,
       count(l)                                 AS listings,
       count(price)                             AS listings_with_price,
       round(percentileCont(price, 0.5), 2)     AS median_price,
       round(100.0 * sum(CASE WHEN l.room_type = 'Entire home/apt' THEN 1 ELSE 0 END) / count(l), 1)
                                                AS pct_entire_home
ORDER BY listings DESC
LIMIT 15;
