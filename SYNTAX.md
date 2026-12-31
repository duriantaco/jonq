## Basic Syntax

The general form of a jonq query is:
```bash
select [distinct] <fields> [from <path>] [if|where <condition>] [group by <fields> [having <condition>]] [sort <field> [asc|desc]] [limit N]
```

jonq query syntax is for JSON extraction and reshaping. CLI behavior such as
output formats, streaming, watch mode, and shell completions is configured with
command-line flags rather than inside the query string.
See the [Usage Guide](USAGE.md#network-log-reports) for the `triage` and
`connections` subcommands.

## SELECT Statement
Every jonq query must begin with select, followed by one or more fields to retrieve.

### Field Selection
#### Select All Fields
```bash
select *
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

For a root array, use `from []` to select both a parent field and values from
one child array.

```sql
select name, orders[].item as ordered_item from []
```

In a mixed parent and child projection, filters apply to the parent. To
filter by child fields, select the child rows with `from [].orders`. Query
independent child arrays separately. Selecting an indexed value such as
`orders[0].item` or an aggregate such as `count(orders)` keeps one row per
parent.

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

### Supported Operators

| Operator | Description |
|----------|-------------|
| `=`, `==` | Equal to |
| `!=` | Not equal to |
| `>` | Greater than |
| `<` | Less than |
| `>=` | Greater than or equal to |
| `<=` | Less than or equal to |
| `between` | Range check |
| `contains` | Substring check |
| `in` | Set membership |
| `like` | Pattern matching |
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

`like` matches the whole value and is case-sensitive. Use `%` for zero or more
characters, including newlines. All other characters match literally.

```bash
select * if name like 'Al'        # exactly "Al"
select * if name like 'Al%'       # starts with "Al"
select * if name like '%ice'      # ends with "ice"
select * if name like '%li%'      # contains "li"
select * if name like 'A%n'       # starts with "A" and ends with "n"
select * if email like '%@gmail%' # contains "@gmail"
```

Strings and numbers can match. Missing fields, nulls, booleans, arrays, and
objects do not match. Use `tags[] like 'a%'` to select a row once if any tag
starts with `a`.

### BETWEEN Operator
```bash
select name, age if age between 25 and 35
```

### CONTAINS Operator
```bash
select * if name contains 'li'
```

### Nested Field Conditions
```bash
select name if profile.age > 30
select name if orders[0].price > 100
select name if profile.address.city = 'New York'
```

## Sorting and Limiting

### Sorting
Use `sort` followed by a field name to sort results:
```bash
select name, age sort age
```

### Sort Direction
Specify `asc` (default) or `desc` for ascending or descending order:
```bash
select name, age sort age asc
select name, age sort age desc
```

### Limiting Results
Use `limit` as a standalone clause:
```bash
select name, age limit 5
select * if age > 25 limit 10
select city, count(*) as cnt group by city limit 3
```

Or add a number after the sort direction (inline limit):
```bash
select name, age sort age desc 5
```

## Aggregation Functions
jonq supports the following aggregation functions:

### count
Count the number of items:
```bash
select count(*) as user_count
select count(orders) as orders_count
```

### count(distinct)
Count unique values:
```bash
select count(distinct city) as unique_cities
select count(distinct status) as status_count
```

### sum
Calculate the sum of numeric values:
```bash
select sum(age) as total_age
select sum(price) as total_sales from [].orders
```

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

## String Functions
jonq supports scalar string functions:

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

## Math Functions
jonq supports scalar math functions:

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

## COALESCE

Return the first non-null value. A missing field counts as null, and `false` is preserved.

```bash
select coalesce(nickname, name) as display_name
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
global input state.
