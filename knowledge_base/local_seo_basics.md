# Local SEO Basics

## Title tags
Every page needs a unique `<title>`. Keep it around 50-60 characters so it is not truncated in
search results. For local businesses, lead with the primary service and include the city:
"Emergency Plumber in Austin, TX | Smith Plumbing". A missing or generic title ("Home") is a
high-severity issue because the title is the main headline in search results.

## Meta descriptions
Write a unique meta description of roughly 120-160 characters per page. It does not directly
affect rankings but strongly influences click-through rate. Include the service, the location
and a reason to click (free quote, same-day service). A missing meta description lets Google
pick arbitrary page text: medium severity.

## Headings
Use exactly one H1 that states what the page is about, ideally with the primary service and
location. Use H2/H3 to structure sections (services, service area, reviews, FAQ). Multiple H1s
or no H1 at all is a medium-severity issue.

## NAP consistency
Name, Address and Phone (NAP) must be identical on the website, the Google Business Profile and
directory listings. Show the NAP in the site footer or on a contact page as crawlable text, not
only inside an image. Inconsistent or missing NAP is a high-severity local SEO issue.

## LocalBusiness schema markup
Add schema.org `LocalBusiness` (or a more specific subtype such as `Plumber`, `Dentist`,
`Restaurant`) as JSON-LD on the homepage and contact page. Include name, address
(`PostalAddress`), telephone, url, openingHoursSpecification, geo coordinates and `sameAs`
links to social profiles. Missing local business schema is a medium-severity issue; invalid
JSON-LD that fails to parse is high severity because search engines ignore it entirely.

## Technical foundations
Serve the site over HTTPS. Declare a canonical URL to avoid duplicate content. Include a
`<meta name="viewport">` tag; without it the page is not mobile friendly, which is high severity
because Google uses mobile-first indexing. Give images descriptive alt text.

## Content
Thin pages (under ~300 words) rarely rank for competitive local terms. Create a dedicated page
per core service and per main service area rather than listing everything on one page.
