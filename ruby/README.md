# Ruby port of the HN parser

`lib/hn_parser.rb` mirrors `parsers/hn.py` (Nokogiri's HTML5 parser instead of lexbor).
The spec checks it against the **same** fixtures and reviewed `.expected.json` oracles as
the Python tests, so both ports must produce identical output.

```sh
cd ruby && bundle install && bundle exec rspec
```

CI runs it in the `ruby` job of `.github/workflows/ci.yml`.
