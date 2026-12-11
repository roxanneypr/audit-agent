# Page Speed and Core Web Vitals

## Why speed matters
Core Web Vitals are part of Google's page experience signals, and slow pages lose visitors:
the probability of a bounce rises sharply as mobile load time grows from 1 to 5 seconds. Most
local-search traffic is mobile, so the mobile results matter most.

## Largest Contentful Paint (LCP)
Measures loading: when the largest visible element renders. Good: 2.5 s or less. Needs
improvement: 2.5-4.0 s. Poor: over 4.0 s. Common fixes: compress and correctly size hero images,
serve modern formats (WebP/AVIF), preload the LCP image, reduce server response time, remove
render-blocking CSS/JS. Poor mobile LCP is a high-severity issue.

## Interaction to Next Paint (INP)
Measures responsiveness to user input (it replaced First Input Delay in March 2024). Good:
200 ms or less. Needs improvement: 200-500 ms. Poor: over 500 ms. Fixes: break up long
JavaScript tasks, defer third-party scripts (chat widgets, trackers), reduce main-thread work.
Total Blocking Time (TBT) is the lab proxy: aim for under 200 ms.

## Cumulative Layout Shift (CLS)
Measures visual stability. Good: 0.1 or less. Needs improvement: 0.1-0.25. Poor: over 0.25.
Fixes: set width/height on images and embeds, reserve space for ads and banners, avoid
inserting content above existing content, use `font-display` carefully.

## Other metrics
First Contentful Paint: good at 1.8 s or less. Time to First Byte: good at 0.8 s or less; a slow
TTFB points to hosting, caching or backend issues.

## Lighthouse performance score
The PageSpeed Insights performance score (0-100) summarizes lab metrics. 90-100 is good,
50-89 needs improvement, 0-49 is poor. A mobile score under 50 is high severity; 50-89 is
medium. Field data (real Chrome users) is more authoritative than lab data when available.

## Prioritizing fixes
Use the "opportunities" PageSpeed reports, ordered by estimated savings. Image optimization,
removing unused JavaScript and enabling text compression and caching usually give the largest
wins for small-business sites built on page builders.
