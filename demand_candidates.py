from scripts.brand_video.demand import Demand, queries
ABOUT = "in excel google sheets file online windows mac linux iphone android from contacts calendar formula example calculator converter export import"
T = """How to Convert ICS to CSV
How to Export Google Calendar to Excel
How to Convert VCF to CSV
How to Convert VCF to Excel
How to Check SHA256 Checksum
How to Verify a SHA256 Checksum on Windows
How to Convert YAML to JSON
How to Convert JSON to YAML
How to Convert Unix Timestamp to Date
How to Convert Epoch Time to Date
How to Calculate Hours Worked
How to Calculate Hours and Minutes Between Two Times
How to Calculate Aspect Ratio
How to Calculate a Subnet Mask
How to Subnet an IPv4 Network
How to Convert Decimal to Fraction
How to Find GCD and LCM
How to Simplify Ratios
How to Calculate Dilution Factor
How to Calculate Half Life
How to Read a Cron Expression
How to Schedule a Cron Job
How to Calculate Sample Size
How to Calculate Linear Regression
How to Validate JSON Schema
How to Convert Excel Serial Number to Date
How to Find the Week Number of a Date
How to Calculate Print Size from Pixels
How to Calculate DPI
How to Encode and Decode a URL
How to Find Time Difference Between Time Zones
How to Convert Time Zones
How to Convert Gregorian to Hijri Date
How to Find the Qibla Direction
How to Calculate Prayer Times
How to Find Hidden Characters in Text
How to Calculate Leap Years
How to Read a Tide Table
How to Convert Punycode""".splitlines()
d = Demand(brand="contifield")
for t in T:
    real = d(t, ABOUT)
    print("DEMAND", "YES" if real else "no ", t, "<-", real, "|", "; ".join(d.ask(queries(t)[0])[:6]))
