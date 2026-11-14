# UNICODE
- \u1234 
`
{
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "name": { "type": "string" },
    "age": { "type": "integer", "minimum": 0 },
    "email": { "type": "string" },
    "\u12345asd": {"type":"string"},
    "asd": {"type":"string"}
  },
  "required": ["name", "email","\u12345asd"]
}
{
  "name": "John Doe",
  "age": 30,
  "email": "john@example.com",
  "ሴ5asd":"dadfa"
}
`
