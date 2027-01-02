## Basic Syntax

The general form of a jonq query is:
```bash
select [distinct] <fields> | select * except (<fields>) [from <path>] [if|where <condition>] [group by <fields> [having <condition>]] [sort|order by <field> [asc|desc], ...] [limit N] [offset M]
```

jonq query syntax is for JSON extraction and reshaping. CLI behavior such as
output formats, streaming, watch mode, and shell completions is configured with
command-line flags rather than inside the query string.

## SELECT Statement
Every jonq query must begin with select, followed by one or more fields to retrieve.

### Field Selection
#### Select All Fields
```bash
select *
select * except (secret, metadata.internal)
select * exclude (raw_body)
```

#### Select Specific Fields
```bash
select name, age, city
```

#### DISTINCT
Return only unique rows:
```bash
select distinct city
select distinct name, city
```

#### Field Aliases
Use `as` to rename fields:
```bash
select name, age as years_old
```

#### Nested Fields
Use dot notation to access nested fields:
```bash
select name, profile.age, profile.address.city
```

A nested field is named after its last key, so the query above returns
`name`, `age`, and `city`. When two selected fields would share a name, a
nested field keeps its full path instead. `select id, user.id` returns `id`
and `user.id`. If names still match, rename one with `as`.

#### Array Elements
Use square brackets to access array elements:
```bash
select name, orders[0].item, scores[1]
```

#### Nested Arrays with FROM
Use `from <path>` when each output row should come from a nested array:
```bash
select order_id, item, price from [].orders
select order_id, item, price from [].orders if price > 800
select type, name from products
```

jonq reports an error when the input has no array at the `from` path, for
example when the path is misspelled or points to an object. When the input is
an array of records, start the path with `[]`, as in `from [].orders`. Records
without the child array are skipped.

File validation checks child fields whenever at least one child exists.
If every child array is empty, jonq can check the array name but cannot
verify the spelling of its child fields.

For a root array, use `from []` to select both a parent field and values from
one child array.

```sql
select name, orders[].item as ordered_item from []
```

Each order produces one row. A parent with no orders produces no rows.
An order without an `item` still produces a row with a null `ordered_item`.
In a mixed parent and child projection, filters apply to the parent. To
filter by child fields, select the child rows with `from [].orders`. Query
independent child arrays separately. Selecting an indexed value such as
`orders[0].item` or an aggregate such as `count(orders)` keeps one row per
parent.

A filter on a child path keeps each parent row once when any child value
matches. `not` negates that test, so the second query keeps parents with no
`urgent` tag, including parents with no tags.

```sql
select id if tags[] = 'urgent'
select id if not tags[] = 'urgent'
```

#### Fields with Special Characters
Use quotes for fields with spaces or special characters:

```bash
select 'first name', "last-name", user."login-count"
```

## Filtering with IF

Use `if` to filter results based on conditions. `where` is accepted as an alias.

### Basic Comparisons

```bash
select name, age if age > 30
select name, age where age > 30
select name, city if city = 'New York'
```

In an ordered comparison using `>`, `<`, `>=`, or `<=`, a numeric literal requires the other operand to be a JSON number. For example, `age > 30` can match `35` but skips `"35"`, `null`, and missing ages.

When comparing two fields, both values must be numbers or both must be
strings. `items[].price > items[].cap` compares each item's own price and cap.

### Supported Operators

| Operator | Description |
|----------|-------------|
| `=`, `==` | Equal to |
| `!=` | Not equal to |
| `>` | Greater than |
| `<` | Less than |
| `>=` | Greater than or equal to |
| `<=` | Less than or equal to |
| `between` / `not between` | Range check |
| `contains` / `not contains` | Substring check |
| `in` / `not in` | Set membership |
| `like` / `not like` | Case-sensitive wildcard pattern matching (`%`) |
| `ilike` / `not ilike` | Case-insensitive wildcard pattern matching (`%`) |
| `matches` / `~` / `not matches` | Regular expression matching |
| `not` | Logical negation |

### Logical Operators

`and`: Logical AND
`or`: Logical OR

### Complex Conditions
```bash
select name, age if age > 25 and city = 'New York'
select name, age if age > 30 or city = 'Los Angeles'
select name, age if (age > 30 and city = 'Chicago') or (age < 25 and city = 'New York')
```

### IN Operator
Check if a field's value is in a set of values:
```bash
select * if city in ('New York', 'Chicago', 'Los Angeles')
select name if status in ('active', 'pending')
```

### NOT Operator
Negate a condition:
```bash
select * if not age > 30
select * if not city = 'New York'
```

### LIKE Operator
Pattern matching with `%` as wildcard:
```bash
select * if name like 'Al%'       # starts with "Al"
select * if name like '%ice'      # ends with "ice"
select * if name like '%li%'      # contains "li"
select * if email like '%@gmail%' # contains "@gmail"
select * if code like 'A%-%'      # starts with "A" and contains a later "-"
```
The pattern matches the whole value, so `like 'Al'` matches only `Al`. `%` stands for any characters, including none. Other characters, such as `.` and `(`, match themselves, and matching is case-sensitive. Strings and numbers can match. Null values never do.

### BETWEEN Operator
```bash
select name, age if age between 25 and 35
```

### CONTAINS Operator
```bash
select * if name contains 'li'
```

### Functions and Expressions in IF / WHERE
Scalar functions, unary negation, `coalesce`, and arithmetic expressions work inside `if` / `where` conditions with null- and type-safe evaluation (missing, `null`, non-numeric, and divide-by-zero operands evaluate to `null` rather than crashing):
```bash
select name where upper(trim(city)) = 'NEW YORK'
select name where upper(city) in ('NY', 'LA')
select name where length(tags) between 1 and 3
select name where price * qty > 100
select name where coalesce(retries, 0) >= 3
select name where substr(created_at, 0, 10) = '2026-01-01'
select name where type(age) = 'number'
```
Cross-row aggregate functions (`sum`, `avg`, `min`, `max`, `count`) are not allowed in `where`; use `length(...)` for per-row array length or `having` with `group by`.

### Nested Field Conditions
```bash
select name if profile.age > 30
select name if orders[0].price > 100
select name if profile.address.city = 'New York'
```

## Sorting and Limiting

### Sorting
Use `sort` (or `order by`) with one or more comma-separated fields:
```bash
select name, age sort age
select name, city, age order by city asc, age desc
```

### Sort Direction
Specify `asc` (default) or `desc` for ascending or descending order:
```bash
select name, age sort age asc
select name, age sort age desc
```

### Limiting and Paging Results
Use `limit` and/or `offset` as standalone clauses:
```bash
select name, age limit 5
select name, age sort age desc limit 10 offset 20
select * if age > 25 offset 5
select city, count(*) as cnt group by city limit 3
```

Or add a number after the sort direction (inline limit):
```bash
select name, age sort age desc 5
```

## Aggregation Functions
Selecting only aggregates gives one summary of the filtered rows. With
`group by`, each group gets its own summary. Alongside row fields, aggregates
read arrays within that row. For example, `select id, sum(orders[].price) as total`
returns one total per parent. Use `select sum(price) as total from [].orders`
for one total across all orders.

With no numeric inputs, `sum` returns zero and `avg` returns null.

### count
Count the number of items:
```bash
select count(*) as user_count
select count(orders) as orders_count
```
`count(*)` counts rows. `count(field)` counts rows where the field is present and not null.
Alongside a row field, `select id, count(orders) as n` counts the orders
in each row. `count(orders[].price)` counts only orders with a non-null price.

### count(distinct)
Count unique non-null values. Both `false` and `0` count and are distinct.
```bash
select count(distinct city) as unique_cities
select count(distinct status) as status_count
```

### sum
Calculate the sum of numeric values:
```bash
select sum(age) as total_age
select sum(price) as total_sales from [].orders
select sum(price * qty) as revenue from [].orders
```
An aggregate can take a calculation on each row. A row where an operand is
missing or null is skipped. To calculate with two fields from the same child
row, select those rows with `from` and use the field names relative to that source.
jonq rejects calculations that would pair every value from one child array
with every value from another.

### avg
Calculate the average of numeric values:
```bash
select avg(age) as average_age
select avg(price) as average_price from [].orders
```

### max
Find the maximum value:
```bash
select max(age) as oldest
select max(price) as highest_price from [].orders
```

### min
Find the minimum value:
```bash
select min(age) as youngest
select min(price) as lowest_price from [].orders
```

`min` and `max` use the numbers in a column. A column with no numbers is
compared as text. For chronological results, normalize timestamps to a
common UTC format such as `YYYY-MM-DDTHH:MM:SSZ`.

```bash
select team, max(closed_at) as last_closed group by team
```

## String Functions
jonq supports composable scalar string functions (which can be nested, such as `upper(trim(name))`):

### upper
Convert to uppercase:
```bash
select upper(name) as name_upper
```

### lower
Convert to lowercase:
```bash
select lower(city) as city_lower
```

### length
Get string length:
```bash
select length(name) as name_len
```

### split, join, replace, substr
Shape strings and arrays into clean columns:
```bash
select name, join(tags, ', ') as tags
select split(email, '@') as parts
select replace(url, 'https://', '') as host_path
select substr(created_at, 0, 10) as day
```

## Math Functions
jonq supports composable scalar math functions (which can wrap arithmetic or aggregates, such as `round(price * 1.1)` or `round(avg(age))`):

### round
Round to nearest integer:
```bash
select round(price) as price_rounded
```

### abs
Absolute value:
```bash
select abs(balance) as abs_balance
```

### ceil
Round up:
```bash
select ceil(score) as score_ceil
```

### floor
Round down:
```bash
select floor(score) as score_floor
```

## Grouping with GROUP BY
Group data and perform aggregations per group:
```bash
select city, count(*) as user_count group by city
select city, avg(age) as avg_age group by city
select profile.address.city, count(*) as user_count group by profile.address.city
```

### HAVING
Filter groups after aggregation:
```bash
select city, count(*) as cnt group by city having cnt > 2
select city, avg(age) as avg_age group by city having avg_age > 30
select city, count(*) as cnt, avg(age) as avg_age group by city having cnt > 1 and avg_age > 25
```

## CASE/WHEN Expressions

Conditional logic inline:
```bash
select case when age > 30 then 'senior' when age > 25 then 'mid' else 'junior' end as level
select name, case when status = 'active' then 'yes' else 'no' end as is_active
```

`CASE` must be followed by one or more `WHEN ... THEN ...` pairs, an optional `ELSE`, and closed with `END`.

## COALESCE / DEFAULT

Return the first non-null value. A missing field counts as null, and `false` is preserved. `default(x, fallback)` is a two-argument alias.

```bash
select coalesce(nickname, name) as display_name
select default(nickname, 'anonymous') as display_name
select coalesce(a, b, c) as first_available
```

Works with nested functions:
```bash
select coalesce(todate(timestamp), 'unknown') as date
```

## String Concatenation

Use `||` (SQL standard) or `+` to concatenate strings:
```bash
select first || ' ' || last as full_name
select name + ' (' + city + ')' as label
```

## IS NULL / IS NOT NULL

Check for null values in conditions:
```bash
select name if email is not null
select name if nickname is null
```

## Type Casting Functions

| Function | Description | jq equivalent |
|----------|-------------|---------------|
| `int(x)` | Convert to integer | `tonumber \| floor` |
| `float(x)` | Convert to float | `tonumber` |
| `str(x)` / `string(x)` | Convert to string | `tostring` |
| `type(x)` | Get type name | `type` |

```bash
select int(price) as price
select str(code) as code_str
select type(value) as val_type
```

## Date/Time Functions

| Function | Description | jq equivalent |
|----------|-------------|---------------|
| `todate(x)` / `date(x)` | Epoch -> ISO 8601 | `todate` |
| `fromdate(x)` / `timestamp(x)` | ISO 8601 -> epoch | `fromdate` |

```bash
select todate(created_at) as date
select date(timestamp) as d
```

Null-safe: returns `null` instead of crashing on null input.

## Utility Functions

| Function | Description |
|----------|-------------|
| `keys(x)` | Object keys |
| `values(x)` | Object values |
| `trim(x)` | Strip leading/trailing spaces |
| `ltrim(x)` / `rtrim(x)` | Strip left/right spaces |
| `tojson(x)` | Value -> JSON string |
| `fromjson(x)` | JSON string -> value |
| `reverse(x)` | Reverse array |
| `sort(x)` | Sort array |
| `unique(x)` | Unique array values |
| `flatten(x)` | Flatten nested arrays |
| `to_entries(x)` | Object -> `[{key, value}]` |
| `from_entries(x)` | `[{key, value}]` -> object |

## Arithmetic Expressions
jonq supports basic arithmetic expressions:
```bash
select name, age + 10 as age_plus_10
select name, max(orders[].price) - min(orders[].price) as price_range
```

## Complex Query Examples

### Filtering with Multiple Conditions
```bash
select name, age if age > 25 and (city = 'New York' or city = 'Chicago')
```

### Nested Fields with Group By
```bash
select profile.address.city, count(*) as user_count, avg(profile.age) as avg_age group by profile.address.city
```

### Aggregation with Filtering
```bash
select sum(price) as total_sales from [].orders if price > 100
```

### Combining Multiple Features
```bash
select profile.address.city, count(*) as user_count, avg(profile.age) as avg_age if profile.age > 25 group by profile.address.city sort user_count desc 5
```

### Quoted String Values
When using string values in conditions, use single or double quotes:
```bash
select name, city if city = 'New York'
select name, city if city = "Los Angeles"
```

### Special Character Handling
Field names with special characters require quotes:
```bash
select "user-id", 'total$cost'
select name if "user-id" > 100
```

### Null Handling
jonq automatically handles null values in JSON input:
```bash
select name, age if age is not null
```

## Streaming Compatibility

The `--stream` CLI flag supports row-wise queries over root-array JSON. It is
compatible with field selection, expressions, and `if` filters. It rejects
aggregations, `group by`, `sort`, `distinct`, and `limit` because those require
global input state. A root index such as `from [1].orders` also needs batch
mode. An index within each row, as in `from [].orders[0].items`, works in
streaming mode.
